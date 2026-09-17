"""Identifier helpers (ULIDs, W3C trace ids)."""

from __future__ import annotations

import secrets

from ulid import ULID


def new_id() -> str:
    return str(ULID())


def new_trace_id() -> str:
    return secrets.token_hex(16)
