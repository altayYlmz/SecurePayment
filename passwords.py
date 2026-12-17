"""HW3-vulnerable password storage.

Insecure on purpose: passwords are stored as a single, unsalted SHA-256 digest.
SHA-256 is a fast general-purpose hash, so an attacker who reads the accounts
table can brute-force or rainbow-table the digests, and two accounts that pick
the same password end up with the identical stored value.
"""
import hashlib
import secrets


def hash_password(password):
    if not 12 <= len(password) <= 128 or not password.strip():
        raise ValueError("Choose a nonblank password of 12 to 128 characters")
    # No salt and no key-stretching: the whole weakness lives on this line.
    return hashlib.sha256(password.encode()).hexdigest()


def verify(password, stored):
    candidate = hashlib.sha256(password.encode()).hexdigest()
    return secrets.compare_digest(candidate, stored or "")
