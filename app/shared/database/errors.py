"""Map a specific unique constraint violation across the supported dialects."""

from sqlite3 import SQLITE_CONSTRAINT_UNIQUE
from sqlite3 import IntegrityError as SQLiteIntegrityError

from psycopg.errors import UniqueViolation
from sqlalchemy.exc import IntegrityError


def is_unique_violation(error: IntegrityError, constraint: str, sqlite_columns: str) -> bool:
    original = error.orig
    if isinstance(original, UniqueViolation):
        return original.diag.constraint_name == constraint
    return (
        isinstance(original, SQLiteIntegrityError)
        and original.sqlite_errorcode == SQLITE_CONSTRAINT_UNIQUE
        and str(original) == f"UNIQUE constraint failed: {sqlite_columns}"
    )
