import hashlib
import hmac
import secrets

from fastapi import Header, HTTPException

from . import config
from .db import execute, fetchrow


def digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def bearer(authorization):
    return authorization.removeprefix("Bearer ").strip()


async def create_key(team_id):
    key = f"tk-{secrets.token_urlsafe(32)}"
    await execute("INSERT INTO keys (team_id, hash, prefix) VALUES ($1, $2, $3)", team_id, digest(key), key[:8])
    return key


async def team_for(authorization):
    return await fetchrow(
        """SELECT teams.*, keys.id AS key_id FROM keys JOIN teams ON teams.id = keys.team_id
        WHERE keys.hash = $1 AND NOT keys.revoked""",
        digest(bearer(authorization)),
    )


def admin(authorization: str = Header("")):
    if not config.ADMIN_TOKEN or not hmac.compare_digest(bearer(authorization).encode(), config.ADMIN_TOKEN.encode()):
        raise HTTPException(401, "Invalid admin token")
