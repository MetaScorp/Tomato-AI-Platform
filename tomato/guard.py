import json
import re

from jsonschema import SchemaError, ValidationError, validate

PII = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)),
    ("PHONE", re.compile(r"(?<![\w-])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\w-])")),
    ("AADHAAR", re.compile(r"(?<![\w-])\d{4}[\s-]?\d{4}[\s-]?\d{4}(?![\w-])")),
]
OPAQUE = {"model", "id", "tool_call_id", "url", "data", "extra_content"}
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


def scrub(value, strict=False):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [scrub(v, strict) for v in value]
    if isinstance(value, dict):
        return {
            k: v if k in OPAQUE and not strict else scrub_arguments(v) if k == "arguments" else scrub(v, strict)
            for k, v in value.items()
        }
    if strict and type(value) is int and redact(str(value)) != str(value):
        return redact(str(value))
    return value


def scrub_arguments(value):
    if not isinstance(value, str):
        return scrub(value)
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return redact(value)
    clean = scrub(parsed, strict=True)
    return value if clean == parsed else json.dumps(clean, ensure_ascii=False)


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
