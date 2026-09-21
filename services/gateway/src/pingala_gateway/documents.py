"""Last-known copies of the documents a project resumes from (T043).

Modules keep sites, intents and variants in memory for now, so after a restart of the local
preview the gateway may still know a project's ids (``project_resources``) while the modules have
forgotten the objects. The gateway keeps a copy of the working design's documents (site, intent,
variant) in object storage and reads them back only when the owning module answers ``NOT_FOUND``.

Restricted projects (RFC-0003) keep no copies: their documents may paraphrase a client brief.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pingala_common.errors import PingalaError
from pingala_common.storage import ObjectStorage

from pingala_gateway.state import GatewayState

log = logging.getLogger(__name__)

#: Documents kept per kind, with the module that owns them and its path.
MODULE_PATHS = {"site": ("site", "/sites/{}"), "intent": ("intent", "/intents/{}")}


def document_key(kind: str, document_id: str) -> str:
    return f"documents/{kind}/{document_id}.json"


def remember(storage: ObjectStorage, kind: str, document: dict[str, Any]) -> None:
    """Keep a copy of ``document`` (best effort: storage trouble never fails the request)."""
    document_id = document.get("id")
    if not isinstance(document_id, str) or not document_id:
        return
    try:
        storage.put_bytes(
            document_key(kind, document_id),
            json.dumps(document, ensure_ascii=False).encode("utf-8"),
            "application/json",
        )
    except (OSError, PingalaError) as exc:  # pragma: no cover - storage failure
        log.warning("could not keep a copy of %s %s: %s", kind, document_id, exc)


def recall(storage: ObjectStorage, kind: str, document_id: str) -> dict[str, Any] | None:
    key = document_key(kind, document_id)
    try:
        if not storage.exists(key):
            return None
        document: dict[str, Any] = json.loads(storage.get_bytes(key))
    except (OSError, ValueError, PingalaError) as exc:  # pragma: no cover - storage failure
        log.warning("could not read the copy of %s %s: %s", kind, document_id, exc)
        return None
    return document


def forget(storage: ObjectStorage, kind: str, document_id: str) -> None:
    try:
        key = document_key(kind, document_id)
        if storage.exists(key):
            storage.delete(key)
    except (OSError, PingalaError) as exc:  # pragma: no cover - storage failure
        log.warning("could not remove the copy of %s %s: %s", kind, document_id, exc)


async def module_document(
    state: GatewayState, kind: str, document_id: str, source: str | None = None
) -> dict[str, Any]:
    """The document from its module, or the kept copy when the module no longer has it."""
    if kind == "variant":
        module, path = source or "generator", "/variants/{}"
    else:
        module, path = MODULE_PATHS[kind]
    try:
        document: dict[str, Any] = await state.modules[module].get(path.format(document_id))
        return document
    except PingalaError as exc:
        if exc.code != "NOT_FOUND":
            raise
        kept = recall(state.storage, kind, document_id)
        if kept is None:
            raise
        log.info("%s %s restored from the gateway's copy", kind, document_id)
        return kept
