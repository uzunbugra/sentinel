# =============================================================================
# SentinelFlow - Password Utilities
# =============================================================================
"""
Password hashing and verification using bcrypt.
"""

from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    """Hash a password using bcrypt."""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """Verify a password against its hash.

    Without a hash (no such account), or with a password nobody can have, the answer is no, after the same time.
    """
    if hashed_password is None or "\x00" in plain_password:  # bcrypt refuses NUL
        pwd_context.dummy_verify()
        return False
    return pwd_context.verify(plain_password, hashed_password)
