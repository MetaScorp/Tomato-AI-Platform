import json

from fastapi import APIRouter, Depends, Request, Response

from .auth import admin
from .control import stats
from .db import fetch

router = APIRouter(dependencies=[Depends(admin)])
TOOLS = [
    {
        "name": "spend_by_team",
        "description": "Spend in INR and tokens per team for a calendar day in IST. days_ago=1 means yesterday.",
        "inputSchema": {"type": "object", "properties": {"days_ago": {"type": "integer", "default": 0}}},
    },
    {
        "name": "platform_stats",
        "description": "Latency, error rate, cache hit rate and spend over the last N hours.",
        "inputSchema": {"type": "object", "properties": {"hours": {"type": "integer", "default": 24}}},
    },
]


async def spend_by_team(days_ago=0):
    return await fetch(
        """SELECT t.name AS team, COALESCE(sum(cost_inr), 0) AS spend_inr,
        sum(prompt_tokens + completion_tokens) AS tokens, count(*) AS requests
        FROM traces JOIN teams t ON t.id = team_id
        WHERE (ts AT TIME ZONE 'Asia/Kolkata')::date = (now() AT TIME ZONE 'Asia/Kolkata')::date - $1::int
        GROUP BY t.name ORDER BY spend_inr DESC""",
        days_ago,
    )


@router.post("/mcp")
async def mcp(request: Request):
    message = await request.json()
    method, params = message.get("method"), message.get("params") or {}
    if "id" not in message:
        return Response(status_code=202)
    reply = {"jsonrpc": "2.0", "id": message["id"]}
    if method == "initialize":
        result = {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "tomato-platform", "version": "1.0.0"},
        }
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "ping":
        result = {}
    elif method == "tools/call" and params.get("name") in {t["name"] for t in TOOLS}:
        handler = spend_by_team if params["name"] == "spend_by_team" else stats
        data = await handler(**params.get("arguments") or {})
        result = {"content": [{"type": "text", "text": json.dumps(data, default=str)}]}
    else:
        return {**reply, "error": {"code": -32601, "message": "Unknown method or tool"}}
    return {**reply, "result": result}
