"""Create disposable fan and admin accounts in an isolated local demo database."""
import asyncio
import os

os.environ["DATABASE"] = "local-test.db"
from server import create_user, rows


async def seed():
    for role in ("fan", "admin"):
        email = role + "@example.test"
        if not rows("SELECT id FROM users WHERE email=?", (email,)):
            await create_user(email, "Practice-match-123", role.title(), role)


if __name__ == "__main__":
    asyncio.run(seed())
