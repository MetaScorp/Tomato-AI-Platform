import json
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import config
from .auth import admin
from .db import fetch, fetchrow
from .providers import client

router = APIRouter(prefix="/api/agent", dependencies=[Depends(admin)])
SYSTEM = (
    "You are Tomato's refund resolution agent. Look up the order before deciding. Use issue_refund to refund; "
    "the tool enforces policy, so report its answer honestly and escalate to a human when it refuses. "
    "Never promise a refund the tool did not confirm."
)


def tool(name, description, **properties):
    parameters = {"type": "object", "properties": properties, "required": list(properties)}
    return {"type": "function", "function": {"name": name, "description": description, "parameters": parameters}}


TOOLS = [
    tool("list_orders", "List the customer's orders"),
    tool("get_order", "Get one order", order_id={"type": "string"}),
    tool("issue_refund", "Refund a delivered order", order_id={"type": "string"}, reason={"type": "string"}),
]


class Ask(BaseModel):
    message: str
    customer_id: str = "cust-1"


async def run_tool(name, args, customer):
    if name == "list_orders":
        return await fetch("SELECT id, item, amount, status FROM orders WHERE customer_id = $1", customer)
    order = await fetchrow("SELECT * FROM orders WHERE id = $1 AND customer_id = $2", args.get("order_id"), customer)
    if not order:
        return {"error": "Order not found for this customer"}
    if name == "get_order":
        return order
    if name != "issue_refund":
        return {"error": "Unknown tool"}
    refunded = await fetchrow(
        """UPDATE orders SET refunded = true WHERE id = $1 AND NOT refunded AND status = 'delivered'
        AND delivered_at > now() - interval '7 days' AND amount <= 2000 RETURNING id, amount""",
        order["id"],
    )
    if refunded:
        return {"refunded": True, **refunded}
    return {"refunded": False, "reason": "Needs a human: not delivered, older than 7 days, above ₹2000 or already refunded"}


@router.post("/chat")
async def chat(ask: Ask):
    if not config.AGENT_API_KEY:
        raise HTTPException(503, "AGENT_API_KEY is not configured")
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ask.message}]
    steps, session = [], uuid.uuid4().hex
    for _ in range(6):
        response = await client.post(
            f"{config.GATEWAY_URL}/v1/chat/completions",
            json={"model": "auto", "messages": messages, "tools": TOOLS},
            headers={"Authorization": f"Bearer {config.AGENT_API_KEY}", "X-Tomato-Route": "refund", "X-Tomato-Session": session},
            timeout=90,
        )
        if response.is_error:
            try:
                error = response.json().get("error", {})
                message = error.get("message", "Gateway request failed")
            except (ValueError, AttributeError):
                message = "Gateway returned an invalid error response"

            raise HTTPException(
                status_code=response.status_code,
                detail=message
            )
        try:
            data = response.json()
            message = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise HTTPException(
                status_code=502,
                detail="Gateway returned an invalid chat completion response"
            )
        messages.append(message)
        if not message.get("tool_calls"):
            return {"reply": message.get("content"), "steps": steps, "session": session}
        for call in message["tool_calls"]:
            name = call["function"]["name"]
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
                result = await run_tool(name, args, ask.customer_id)
            except (json.JSONDecodeError, AttributeError):
                result = {"error": "Invalid tool arguments"}
            steps.append({"tool": name, "result": result})
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, default=str)})
    return {"reply": "I have escalated this to a human agent.", "steps": steps, "session": session}
