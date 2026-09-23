"""The product's chat-edit route, in process: ``POST /intents`` then ``POST /intents/{id}/edits``.

The intent service's own FastAPI app (``pingala_intent.mock.build_app``, the routes the real
service shares) is driven with a test client, so an edit goes through exactly what the Refine box
does: the editable-parameter catalogue with the caps that bind in the intent's mode, the edit
reader (the configured model, else the rule-based ``text_to_patch`` fallback), the measured
library a chat edit that names a place takes its form from (``stated_edits``), ``plan_edit`` /
``build_patch``, the lock check and schema validation. Only ``interpret`` is replaced: it returns
the intent the harness already built (the product's builder,
:func:`pingala_rnd.pipeline.build_intent`).

When the reader answers with options (an ambiguous request), the first enabled option is picked
(``choice``), as a designer clicking the first card would; a plain question is recorded as
``question`` (nothing applied).
"""

from __future__ import annotations

import copy
from collections.abc import Awaitable, Callable
from typing import Any

EditReaderFn = Callable[..., Awaitable[Any]]


class EditPath:
    def __init__(self, edit_reader: EditReaderFn | None = None,
                 edit_reader_id: str | None = None) -> None:
        from fastapi.testclient import TestClient
        from pingala_intent.app import block_corners, library_records
        from pingala_intent.mock import Interpreted, build_app

        self._current: dict[str, Any] | None = None

        async def interpret(body: Any) -> Interpreted:
            assert self._current is not None
            return Interpreted(copy.deepcopy(self._current), None)

        self.reader_id = edit_reader_id or "rules:edit-rules-v1"
        # the library and the measured block corners the product's own app passes
        # (``pingala_intent.app.create_app``): without them a chat edit that names a place has
        # nothing to take its form from, and the harness would not be driving the product's route
        self.app = build_app(mock=False, interpret=interpret, edit_reader=edit_reader,
                             edit_reader_id=edit_reader_id, library=library_records,
                             corners=block_corners)
        self.client = TestClient(self.app, raise_server_exceptions=True)

    def apply(self, intent: dict[str, Any], site: dict[str, Any], text: str) -> dict[str, Any]:
        """The edited intent (``status`` ``applied`` | ``options_chosen``) or why not
        (``not_understood`` | ``question`` | ``no_change`` | ``conflict`` | ``error``)."""
        self._current = copy.deepcopy(intent)
        body = {
            "brief_id": intent["brief_id"],
            "site_context_id": site["id"],
            "project_id": intent.get("project_id"),
            "user_limits": site.get("user_limits") or None,
            "site_context": site,
            "mode": intent.get("mode") or "explore",
        }
        r = self.client.post("/intents", json=body)
        if r.status_code != 201:
            return {"status": "error", "detail": f"create {r.status_code}: {r.text[:300]}"}
        iid = r.json()["id"]
        r = self.client.post(f"/intents/{iid}/edits", json={"text": text})
        reader = r.headers.get("X-Pingala-Edit-Reader")
        if r.status_code == 201:
            return self._applied(r.json(), "applied", reader)
        if r.status_code == 200:
            reply = r.json()
            options = [o for o in reply.get("options") or [] if not o.get("disabled")]
            if options:
                first = options[0]
                choice = {"option_id": first["id"], "label": first["label"],
                          "description": first.get("description", ""),
                          "changes": first["changes"]}
                r2 = self.client.post(f"/intents/{iid}/edits",
                                      json={"text": text, "choice": choice})
                if r2.status_code == 201:
                    out = self._applied(r2.json(), "options_chosen", reader)
                    out["options"] = [o.get("label") for o in reply.get("options") or []]
                    return out
                return {"status": "error", "reader": reader,
                        "detail": f"choice {r2.status_code}: {r2.text[:300]}"}
            if reply.get("question"):
                return {"status": "question", "reader": reader, "summary": reply["question"]}
            return {"status": "no_change", "reader": reader,
                    "summary": " ".join([*(reply.get("notes") or []),
                                         reply.get("understood") or "",
                                         reply.get("unsupported") or ""]).strip()}
        detail = r.text[:300]
        status = "not_understood" if r.status_code in (400, 422) else (
            "conflict" if r.status_code == 409 else "error")
        return {"status": status, "reader": reader, "detail": detail}

    @staticmethod
    def _applied(child: dict[str, Any], status: str, reader: str | None) -> dict[str, Any]:
        changed = {}
        for op in child.get("diff") or []:
            value = op.get("value")
            changed[op["path"]] = value.get("value") if isinstance(value, dict) else value
        child = copy.deepcopy(child)
        child["status"] = "confirmed"  # the designer reviews and confirms, then regenerates
        return {"status": status, "reader": reader, "summary": child.get("change_summary"),
                "changed": changed, "intent": child}


__all__ = ["EditPath"]
