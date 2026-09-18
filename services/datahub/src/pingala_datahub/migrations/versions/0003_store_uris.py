"""Data migration: absolute ``file:///...`` storage URIs become ``store://<key>`` (UPS 1.3.0).

RFC-0005 section 2b: ``StorageUri`` is an object-store URI, never a local path (the old URIs leak
the Windows user name and break on any other machine). Rows written by ``LocalStorage`` before
1.3.0 are rewritten:

- ``source_datasets.storage_uri`` (raw stage payloads): key relative to the raw cache
  ``<DATA_ROOT>/raw`` -> ``store://osm/cells/...``;
- ``library_versions.resolved_layers`` (library snapshots): key relative to ``<DATA_ROOT>``
  -> ``store://library/<cell>/v0001-<id>.json``.

The root comes from the Alembic config attribute ``data_root`` (``Database.migrate(data_root=)``;
the Data Hub app passes ``DATA_ROOT``). Without it, or for a file outside it, the key is what
follows the first ``/raw/`` (payloads) or starts at the first ``/library/`` (snapshots) segment.
Anything else (``s3://``, already ``store://``, unrecognised paths) is left untouched; readers keep a
one-release shim for legacy ``file://`` rows. Downgrade rebuilds ``file://`` URIs when the root is
known and otherwise leaves the rows as they are.

Revision ID: 0003
Revises: 0002
Create Date: 2026-09-18 12:00:00
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

import sqlalchemy as sa
from alembic import context, op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

STORE = "store://"
_DRIVE = re.compile(r"^/[A-Za-z]:/")
#: (table, column, key root below DATA_ROOT, segment the key starts after, keep the segment)
TARGETS = (
    ("source_datasets", "storage_uri", "raw", "raw", False),
    ("library_versions", "resolved_layers", "", "library", True),
)


def _data_root() -> str | None:
    try:
        root = context.config.attributes.get("data_root")
    except Exception:  # pragma: no cover - offline or programmatic use without a config
        root = None
    return Path(root).resolve().as_posix() if root else None


def _file_path(uri: str) -> str | None:
    """POSIX-style path of a local ``file://`` URI (``C:/x`` on Windows, ``/x`` elsewhere)."""
    parsed = urlparse(uri)
    if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
        return None
    path = unquote(parsed.path).replace("\\", "/")
    return path[1:] if _DRIVE.match(path) else path


def _safe_key(key: str) -> str | None:
    parts = key.split("/")
    if not key or any(p in ("", ".", "..") or ":" in p for p in parts):
        return None
    return str(PurePosixPath(*parts))


def to_store_uri(
    uri: str, data_root: str | None, sub_root: str, segment: str, keep_segment: bool
) -> str | None:
    """``store://<key>`` for a legacy ``file://`` URI, or ``None`` to leave the row alone."""
    path = _file_path(uri) if uri.startswith("file:") else None
    if path is None:
        return None
    if data_root:
        base = f"{data_root.rstrip('/')}/{sub_root}".rstrip("/") + "/"
        if path.lower().startswith(base.lower()):
            key = _safe_key(path[len(base) :])
            return STORE + key if key else None
    token = f"/{segment}/"
    i = path.find(token)
    if i < 0:
        return None
    rest = path[i + len(token) :]
    key = _safe_key(f"{segment}/{rest}" if keep_segment else rest)
    return STORE + key if key else None


def to_file_uri(uri: str, data_root: str, sub_root: str) -> str | None:
    if not uri.startswith(STORE):
        return None
    key = _safe_key(uri[len(STORE) :])
    if key is None:
        return None
    base = Path(data_root) / sub_root if sub_root else Path(data_root)
    return (base / key).as_uri()


Convert = Callable[[str, str, str, bool], str | None]


def _rewrite(convert: Convert) -> None:
    bind = op.get_bind()
    for table, column, sub_root, segment, keep in TARGETS:
        t = sa.table(table, sa.column("id", sa.String()), sa.column(column, sa.Text()))
        rows = bind.execute(sa.select(t.c.id, t.c[column])).all()
        for row_id, uri in rows:
            new = convert(uri, sub_root, segment, keep)
            if new and new != uri:
                bind.execute(sa.update(t).where(t.c.id == row_id).values({column: new}))


def upgrade() -> None:
    root = _data_root()
    _rewrite(lambda uri, sub, seg, keep: to_store_uri(uri, root, sub, seg, keep))


def downgrade() -> None:
    root = _data_root()
    if root is None:
        return  # without the root a store:// key can't be turned back into a local path
    _rewrite(lambda uri, sub, _seg, _keep: to_file_uri(uri, root, sub))
