import re

from .db import fetchrow


async def get(name, version=None):
    return await fetchrow(
        """SELECT * FROM prompts WHERE name = $1 AND version =
        COALESCE($2, (SELECT version FROM live_prompts WHERE name = $1))""",
        name, version,
    )


def render(template, variables):
    missing = sorted(set(re.findall(r"{{\s*(\w+)\s*}}", template)) - set(variables))
    if missing:
        raise ValueError(f"Missing prompt variables: {', '.join(missing)}")
    return re.sub(r"{{\s*(\w+)\s*}}", lambda m: str(variables[m[1]]), template)
