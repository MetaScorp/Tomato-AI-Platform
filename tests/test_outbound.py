import json

from tomato import guard, providers

CALL = {"id": "call_1", "type": "function", "function": {"name": "find", "arguments": '{"phone": 9876543210}'}}


def test_every_text_field_is_redacted():
    body = guard.scrub({
        "model": "auto",
        "user": "a@b.com",
        "messages": [{"role": "user", "name": "9876543210", "content": "hi"}, {"role": "assistant", "tool_calls": [CALL]}],
    })
    assert body["user"] == "[EMAIL]"
    assert body["messages"][0]["name"] == "[PHONE]"
    assert json.loads(body["messages"][1]["tool_calls"][0]["function"]["arguments"]) == {"phone": "[PHONE]"}


def test_foreign_tool_history_is_signed_only_for_gemini():
    body = {"messages": [{"role": "assistant", "tool_calls": [CALL]}]}
    gemini = providers.payload(body, {"provider": "gemini", "model": "g"}, False)
    signature = gemini["messages"][0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"]
    assert signature == "skip_thought_signature_validator"
    other = providers.payload(gemini, {"provider": "groq", "model": "q"}, False)
    assert "extra_content" not in other["messages"][0]["tool_calls"][0]
