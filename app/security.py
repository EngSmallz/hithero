"""Reset-token hashing and constant-time secret comparison.

(Password hashing is deliberately NOT in here: passwords are still hashed and verified with passlib's
sha256_crypt directly in auth.py and admin.py, exactly as before.)
"""
import hashlib
import hmac


def hash_reset_token(token: str) -> str:
    """Password-reset tokens are stored as a SHA-256 hash, so a database leak can't be used to reset accounts."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def secrets_equal(supplied: str, expected: str) -> bool:
    """Constant-time string comparison for secrets (handles non-ASCII input without raising)."""
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))
