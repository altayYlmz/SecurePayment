"""Argon2id via the built-in Node.js 24.7+ crypto API."""
from base64 import b64encode
import json
from pathlib import Path
import secrets
import subprocess


PREFIX = "$argon2id$v=19$m=19456,t=2,p=1$"
HELPER = Path(__file__).with_name("derive.mjs")


def encode(data):
    return b64encode(data).decode("ascii").rstrip("=")


def derive(password, salt):
    try:
        result = subprocess.run(
            ["node", str(HELPER)],
            input=json.dumps({"password": password, "salt": salt}).encode(),
            capture_output=True, timeout=10, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Password hashing requires Node.js 24.7+ on PATH") from exc
    if len(result.stdout) != 32:
        raise RuntimeError("Invalid Argon2id result")
    return PREFIX + salt + "$" + encode(result.stdout)


def hash_password(password):
    if not 12 <= len(password) <= 128 or not password.strip():
        raise ValueError("Choose a nonblank password of 12 to 128 characters")
    return derive(password, encode(secrets.token_bytes(16)))


def verify(password, stored):
    # Unknown users incur the same Argon2id work as registered users.
    salt = stored.split("$")[4] if stored else encode(secrets.token_bytes(16))
    candidate = derive(password, salt)
    return secrets.compare_digest(candidate, stored or "")
