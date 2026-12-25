import json
import re

from jsonschema import SchemaError, ValidationError, validate

PII = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)),
    ("PHONE", re.compile(r"(?<![\w-])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\w-])")),
    ("AADHAAR", re.compile(r"(?<![\w-])\d{4}[\s-]?\d{4}[\s-]?\d{4}(?![\w-])")),
]
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
WORD = (
    "(?:शून्य|एक|दो|तीन|चार|पांच|पाँच|छह|छः|सात|आठ|नौ|zero|one|two|three|four|five|six|seven|eight|nine"
    "|shunya|ek|do|teen|chaar|paanch|chhe|saat|aath|nau)"
)
SPOKEN = re.compile(rf"(?<!\w){WORD}(?:[\s,-]+{WORD}){{9,11}}(?!\w)", re.I)


def redact(text):
    text = SPOKEN.sub("[PHONE]", text)
    for label, pattern in PII:
        for match in reversed(list(pattern.finditer(text.translate(DIGITS)))):
            text = f"{text[:match.start()]}[{label}]{text[match.end():]}"
    return text


def redact_message(message):
    message = dict(message)
    content = message.get("content")
    if isinstance(content, str):
        message["content"] = redact(content)
    elif isinstance(content, list):
        message["content"] = [{**p, "text": redact(p["text"])} if "text" in p else p for p in content]
    if message.get("tool_calls"):
        message["tool_calls"] = [
            {**t, "function": {**t["function"], "arguments": redact(t["function"]["arguments"])}}
            for t in message["tool_calls"]
        ]
    return message


def text_of(message):
    content = message.get("content") or ""
    if isinstance(content, list):
        return " ".join(p.get("text", "") for p in content)
    return content


def blocked_topic(text, topics):
    return next((t for t in topics if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text, re.I)), None)


def schema_of(body):
    spec = body.get("response_format") or {}
    if spec.get("type") == "json_schema":
        return spec["json_schema"].get("schema", {})


def schema_error(content, schema):
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", (content or "").strip())
    try:
        validate(json.loads(text), schema)
    except json.JSONDecodeError as error:
        return text, f"Invalid JSON: {error}"
    except ValidationError as error:
        return text, error.message
    except SchemaError as error:
        return text, f"Invalid schema: {error.message}"
    return text, None
