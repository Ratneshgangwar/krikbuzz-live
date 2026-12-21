"""Provision an administrator in the same DATABASE used by server.py."""
import asyncio
import getpass
import re
import sqlite3
from server import create_user

async def main():
    email = input("New admin email: ").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",email):
        raise SystemExit("Enter a valid email.")
    password = getpass.getpass("New password (12+ characters): ")
    if not 12 <= len(password) <= 256 or password != getpass.getpass("Confirm password: "):
        raise SystemExit("Password length or confirmation failed.")
    try:
        await create_user(email,password,"Match director","admin")
    except sqlite3.IntegrityError:
        raise SystemExit("Email already registered. Use a separate admin email.")
    print("Admin created. Open the Admin sign-in tab.")

if __name__ == "__main__":
    asyncio.run(main())
