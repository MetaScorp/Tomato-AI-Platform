import asyncio
import uuid
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from . import config, evals, limits, prompts, providers, traces
from .auth import admin, create_key
from .db import execute, fetch, fetchrow, r
from .providers import client

router = APIRouter(prefix="/api", dependencies=[Depends(admin)])
hooks = APIRouter(prefix="/api/eval")
Policy = Literal["cheapest", "fastest", "quality"]


class Target(BaseModel):
    model: str
    rate: float = Field(1, ge=0, le=1)


class Split(BaseModel):
    model: str
    share: float = Field(ge=0, le=1)


class Team(BaseModel):
    name: str | None = None
    policy: Policy = "cheapest"
    routes: dict[str, Policy] = {}
    rpm: int = Field(60, ge=0)
    token_budget: int | None = Field(None, ge=0)
    budget_inr: float | None = Field(None, ge=0)
    blocked_topics: list[str] = []
    cache_threshold: float = Field(0.95, ge=0, le=1)
    cache_ttl: int = Field(3600, ge=0)
    ab: Split | None = None
    shadow: Target | None = None


class Prompt(BaseModel):
    name: str
    template: str


class Promote(BaseModel):
    version: int


class Dataset(BaseModel):
    name: str
    cases: list[dict] = Field(min_length=1)


class Run(BaseModel):
    dataset: str
    prompt: str
    versions: list[int]
    models: list[str]


async def insert_team(team):
    data = team.model_dump()
    data["name"] = data["name"] or f"team-{uuid.uuid4().hex[:10]}"
    marks = ",".join(f"${i + 1}" for i in range(len(data)))
    return await fetchrow(
        f"INSERT INTO teams ({','.join(data)}) VALUES ({marks}) ON CONFLICT (name) DO NOTHING RETURNING *",
        *data.values(),
    )


@router.get("/teams")
async def teams():
    rows = await fetch(
        """SELECT teams.*, COALESCE(json_agg(json_build_object('id', keys.id, 'prefix', keys.prefix))
        FILTER (WHERE keys.id IS NOT NULL AND NOT keys.revoked), '[]') AS keys
        FROM teams LEFT JOIN keys ON keys.team_id = teams.id GROUP BY teams.id ORDER BY teams.id"""
    )
    for row in rows:
        row["used_tokens"], row["used_inr"] = await limits.usage(row["id"])
        row.update(limits.forecast(row["used_inr"], row["budget_inr"]))
    return rows


@router.post("/teams", status_code=201)
async def add_team(team: Team):
    row = await insert_team(team)
    if not row:
        raise HTTPException(409, "Team already exists")
    return {**row, "api_key": await create_key(row["id"])}


@router.patch("/teams/{team_id}")
async def update_team(team_id: int, team: Team):
    data = team.model_dump(exclude_unset=True)
    if not data:
        raise HTTPException(400, "Nothing to update")
    assignments = ",".join(f"{name} = ${i + 2}" for i, name in enumerate(data))
    row = await fetchrow(f"UPDATE teams SET {assignments} WHERE id = $1 RETURNING *", team_id, *data.values())
    if not row:
        raise HTTPException(404, "Team not found")
    return row


@router.post("/teams/{team_id}/keys", status_code=201)
async def add_key(team_id: int):
    if not await fetchrow("SELECT id FROM teams WHERE id = $1", team_id):
        raise HTTPException(404, "Team not found")
    return {"api_key": await create_key(team_id)}


@router.delete("/keys/{key_id}", status_code=204)
async def revoke_key(key_id: int):
    await execute("UPDATE keys SET revoked = true WHERE id = $1", key_id)


@router.get("/prompts")
async def list_prompts():
    return await fetch(
        """SELECT p.*, p.version = l.version AS live FROM prompts p
        LEFT JOIN live_prompts l USING (name) ORDER BY name, version"""
    )


@router.post("/prompts", status_code=201)
async def add_prompt(prompt: Prompt):
    row = await fetchrow(
        """INSERT INTO prompts (name, version, template)
        SELECT $1, COALESCE(MAX(version), 0) + 1, $2 FROM prompts WHERE name = $1 RETURNING *""",
        prompt.name, prompt.template,
    )
    await execute("INSERT INTO live_prompts VALUES ($1, $2) ON CONFLICT DO NOTHING", row["name"], row["version"])
    return row


@router.post("/prompts/{name}/promote")
async def promote(name: str, body: Promote):
    if not await prompts.get(name, body.version):
        raise HTTPException(404, "Prompt version not found")
    await execute(
        "INSERT INTO live_prompts VALUES ($1, $2) ON CONFLICT (name) DO UPDATE SET version = $2", name, body.version
    )
    return {"name": name, "version": body.version}


@router.post("/datasets", status_code=201)
async def add_dataset(dataset: Dataset):
    await execute(
        "INSERT INTO datasets VALUES ($1, $2) ON CONFLICT (name) DO UPDATE SET cases = $2",
        dataset.name, dataset.cases,
    )
    return {"name": dataset.name, "cases": len(dataset.cases)}


@router.post("/runs", status_code=202)
async def add_run(run: Run, background: BackgroundTasks):
    if not await fetchrow("SELECT name FROM datasets WHERE name = $1", run.dataset):
        raise HTTPException(404, "Dataset not found")
    for version in run.versions:
        if not await prompts.get(run.prompt, version):
            raise HTTPException(404, f"Prompt version {version} not found")
    if unknown := set(run.models) - {m["model"] for m in config.MODELS}:
        raise HTTPException(400, f"Unknown models: {', '.join(unknown)}")
    run_id = uuid.uuid4().hex
    await execute("INSERT INTO runs (id, config) VALUES ($1, $2)", run_id, run.model_dump())
    if config.INLINE_WORKER:
        background.add_task(evals.run, run_id)
    else:
        await r.xadd(evals.STREAM, {"id": run_id})
    return {"id": run_id}


@router.get("/runs")
async def runs():
    return await fetch("SELECT * FROM runs ORDER BY created_at DESC LIMIT 20")


@router.get("/stats")
async def stats(hours: int = 24):
    if config.INLINE_WORKER:
        await traces.drain()
    where = "ts > now() - make_interval(hours => $1) AND shadow_of IS NULL"
    metrics = """count(*) AS requests,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50,
        percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95,
        avg((status >= 400)::int) AS error_rate, avg(cache_hit::int) AS hit_rate,
        avg(fallback::int) AS fallback_rate, COALESCE(sum(cost_inr), 0) AS spend"""
    summary, by_team, by_variant, shadows = await asyncio.gather(
        fetchrow(f"SELECT {metrics} FROM traces WHERE {where}", hours),
        fetch(f"SELECT t.name AS team, {metrics} FROM traces JOIN teams t ON t.id = team_id WHERE {where} GROUP BY t.name ORDER BY spend DESC", hours),
        fetch(f"SELECT variant, model, {metrics} FROM traces WHERE {where} AND variant IS NOT NULL GROUP BY variant, model", hours),
        fetch(
            """SELECT s.model AS candidate, p.model AS primary_model, count(*) AS samples,
            avg((s.attempts->0->>'similarity')::float) AS similarity,
            avg(s.latency_ms) AS candidate_latency, avg(p.latency_ms) AS primary_latency,
            sum(s.cost_inr) AS candidate_cost, sum(p.cost_inr) AS primary_cost
            FROM traces s JOIN traces p ON p.id = s.shadow_of
            WHERE s.ts > now() - make_interval(hours => $1) GROUP BY 1, 2""",
            hours,
        ),
    )
    breakers = await providers.breaker_states(config.PROVIDERS)
    return {"summary": summary, "teams": by_team, "variants": by_variant, "shadow": shadows, "breakers": breakers}


@router.get("/traces")
async def recent_traces(limit: int = 50, route: str | None = None):
    if config.INLINE_WORKER:
        await traces.drain()
    return await fetch(
        "SELECT * FROM traces WHERE $2::text IS NULL OR route = $2 ORDER BY ts DESC LIMIT $1", min(limit, 200), route
    )


@router.get("/traces/{trace_id}")
async def trace_detail(trace_id: str):
    if config.INLINE_WORKER:
        await traces.drain()
    row = await fetchrow("SELECT * FROM traces WHERE id = $1", trace_id)
    if not row:
        raise HTTPException(404, "Trace not found")
    return row


@router.post("/drill")
async def outage_drill(requests: int = 5):
    team = await insert_team(Team(name=f"drill-{uuid.uuid4().hex[:8]}", budget_inr=config.HOOK_BUDGET_INR, cache_ttl=0))
    key = await create_key(team["id"])

    async def probe(provider, number):
        response = await client.post(
            f"{config.GATEWAY_URL}/v1/chat/completions",
            json={"model": "auto", "messages": [{"role": "user", "content": f"Reply OK ({number})"}], "max_tokens": 200},
            headers={"Authorization": f"Bearer {key}", "X-Tomato-Chaos": f"fail-provider={provider}", "X-Tomato-Route": "drill"},
        )
        return response.status_code, response.headers.get("x-tomato-provider")

    report = []
    try:
        for provider in config.PROVIDERS:
            results = await asyncio.gather(*(probe(provider, i) for i in range(min(requests, 20))))
            report.append({
                "killed": provider,
                "requests": len(results),
                "succeeded": sum(status == 200 for status, _ in results),
                "served_by": sorted({name for _, name in results if name}),
            })
    finally:
        await execute("UPDATE keys SET revoked = true WHERE team_id = $1", team["id"])
    return report


class HookTeam(BaseModel):
    rpm: int = 600
    budget_inr: float | None = None
    blocked_topics: list[str] = []


@hooks.post("/team")
async def eval_team(body: HookTeam | None = None):
    options = (body or HookTeam()).model_dump()
    requested = options["budget_inr"]
    options["budget_inr"] = config.HOOK_BUDGET_INR if requested is None else min(requested, config.HOOK_BUDGET_INR)
    row = await insert_team(Team(**options))
    return {"api_key": await create_key(row["id"])}


@hooks.get("/providers")
async def eval_providers():
    return {"providers": list(config.PROVIDERS)}
