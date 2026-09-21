"""Chat-edit follow-up loop and feedback pool (constitution VIII; RFC-free: gateway-only tables).

Every chat edit is an :class:`EditTurn` (org-scoped, deleted with its project): the intent it
edited, the question and pre-validated options it offered, the option picked and the intent it
made. A picked option is applied from the turn (no second model call) and only on the intent
version it was offered for; anything else is a plain conflict.

Unless the organisation opted out (``Organisation.training_opt_in`` = false; pooling is on by
default, constitution VIII 2.1.2), each turn also feeds one :class:`EditFeedback` record of the
anonymised, cross-organisation training pool: salted hashes
of the organisation, project, user and text (never raw ids), the ambiguity class, the catalogue
digest, the reader, the options offered with their change sets, the choice or the designer's own
answer, the applied values (``[{path, value}]``, no provenance) and the outcome signal:
``kept`` (a later edit, generation or export of the project followed), ``undone`` (Undo), plus an
optional thumbs up/down. Restricted-confidentiality projects contribute without free text: no
edit text, question, option descriptions or custom answer (the text hash and the class stay).
Deleting a project keeps its pooled records (anonymised) and strips any free text left in them
(:func:`strip_project_text`, run by an ORM hook on every project delete).

``pingala edits export`` writes the pool as JSONL (:func:`export_pool`) and ``pingala edits
stats`` summarises it (:func:`pool_stats`).
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections import Counter, defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, cast

from pingala_common.errors import PingalaError
from sqlalchemy import Table, event, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from pingala_gateway.db.models import (
    EditFeedback,
    EditTurn,
    Organisation,
    Project,
    utcnow,
)
from pingala_gateway.db.session import iso

#: Version of the exported record layout (bump when a field changes meaning).
EXPORT_SCHEMA = "pingala.edit-feedback/1"
#: The quiet follow-up after the designer undid a language-model edit.
UNDO_FOLLOW_UP = "Not what you meant? Tell me more."

STALE_OPTIONS = (
    "Those choices were for an earlier version of the design. Describe the change again and "
    "I'll suggest new ones."
)


def ref(salt: str, kind: str, value: str) -> str:
    """Salted hash of an id or text (pool references: never the raw value)."""
    return hmac.new(salt.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:32]


def applied_values(patch: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """``[{path, value}]`` of an edit's RFC 6902 diff (the value only, no provenance notes)."""
    values: list[dict[str, Any]] = []
    for op in patch or []:
        raw = op.get("value")
        value = raw.get("value") if isinstance(raw, dict) and "value" in raw else raw
        if isinstance(value, dict):
            continue  # a whole node without a plain value: not a design value
        values.append({"path": op.get("path"), "value": value})
    return values


def pooled_options(
    options: list[dict[str, Any]] | None, restricted: bool
) -> list[dict[str, Any]] | None:
    """The offered options as pooled: ids, labels and change sets (plus descriptions and the
    disabled reason for standard projects)."""
    if not options:
        return None
    pooled = []
    for option in options:
        item: dict[str, Any] = {
            "id": option.get("id"),
            "label": option.get("label"),
            "changes": [
                {"path": c.get("path"), "value": c.get("value")} for c in option.get("changes", [])
            ],
        }
        if option.get("disabled"):
            item["disabled"] = True
        if not restricted:
            item["description"] = option.get("description", "")
            if option.get("reason"):
                item["reason"] = option["reason"]
        pooled.append(item)
    return pooled


@dataclass(frozen=True)
class EditMeta:
    """What the intent module said about how it read the edit (response headers)."""

    reader: str
    catalogue: str | None
    ambiguity_class: str

    @property
    def interpreted(self) -> bool:
        """Read by a language model (not the rules, not a picked option)."""
        return not self.reader.startswith(("rules:", "choice:"))


async def pooling_enabled(session: AsyncSession, org_id: str) -> bool:
    org = await session.get(Organisation, org_id)
    return bool(org is not None and org.training_opt_in)


async def load_turn(
    session: AsyncSession, turn_id: str, org_ids: Collection[str], project_id: str | None
) -> EditTurn:
    turn = await session.get(EditTurn, turn_id)
    if turn is None or turn.org_id not in org_ids or turn.project_id != project_id:
        raise PingalaError("CONFLICT", STALE_OPTIONS, detail="unknown edit turn")
    return turn


async def record_turn(
    session: AsyncSession,
    *,
    salt: str,
    project: Project,
    user_id: str,
    intent_id: str,
    text: str,
    reply: dict[str, Any],
    meta: EditMeta,
    follow_up_of: EditTurn | None = None,
) -> EditTurn:
    """A new turn (and its pooled record unless the organisation opted out) for a chat edit that
    was read (``reply``: the child intent, or the question / nothing-changed reply)."""
    restricted = project.confidentiality == "restricted"
    child_id = reply.get("id")
    options = reply.get("options") if child_id is None else None
    question = reply.get("question") if child_id is None else None
    turn = EditTurn(
        org_id=project.org_id,
        project_id=project.id,
        intent_id=intent_id,
        child_intent_id=child_id,
        request=None if restricted else text,
        question=question,
        options=options,
        interpreted=meta.interpreted,
        created_by=user_id,
    )
    if await pooling_enabled(session, project.org_id):
        feedback = EditFeedback(
            org_ref=ref(salt, "org", project.org_id),
            project_ref=ref(salt, "project", project.id),
            user_ref=ref(salt, "user", user_id),
            restricted=restricted,
            text=None if restricted else text,
            text_ref=ref(salt, "text", " ".join(text.lower().split())),
            ambiguity_class=meta.ambiguity_class,
            catalogue_digest=meta.catalogue,
            reader=meta.reader,
            interpreted=meta.interpreted,
            follow_up_of=follow_up_of.feedback_id if follow_up_of else None,
            question=None if restricted else question,
            options_shown=bool(options),
            options=pooled_options(options, restricted),
            applied_patch=applied_values(reply.get("diff")) if child_id else None,
            outcome="pending" if child_id else "none",
        )
        session.add(feedback)
        await session.flush()
        turn.feedback_id = feedback.id
    session.add(turn)
    await session.flush()
    return turn


async def _feedback(session: AsyncSession, turn: EditTurn) -> EditFeedback | None:
    return await session.get(EditFeedback, turn.feedback_id) if turn.feedback_id else None


async def resolve_choice(
    session: AsyncSession, turn: EditTurn, option_id: str, child: dict[str, Any]
) -> None:
    """The designer picked ``option_id`` of ``turn``; ``child`` is the intent it made."""
    turn.chosen_option_id = option_id
    turn.child_intent_id = child["id"]
    feedback = await _feedback(session, turn)
    if feedback is not None:
        feedback.chosen_option_id = option_id
        feedback.applied_patch = applied_values(child.get("diff"))
        feedback.outcome = "pending"
        feedback.resolved_at = utcnow()


async def resolve_custom(session: AsyncSession, turn: EditTurn, answer: str) -> None:
    """The designer answered ``turn``'s question in their own words (restricted: not kept)."""
    feedback = await _feedback(session, turn)
    if feedback is not None:
        feedback.custom_answer = None if feedback.restricted else answer
        feedback.resolved_at = utcnow()


def find_option(turn: EditTurn, option_id: str) -> dict[str, Any]:
    for option in turn.options or []:
        if option.get("id") == option_id:
            if option.get("disabled"):
                raise PingalaError(
                    "CONFLICT",
                    str(option.get("reason") or "That choice isn't possible with this design."),
                )
            return option
    raise PingalaError("CONFLICT", STALE_OPTIONS, detail="unknown option")


async def mark_kept(
    session: AsyncSession, project_id: str, *, except_intent: str | None = None
) -> int:
    """A later edit, generation or export happened: applied, still-pending edits of the project
    are ``kept`` (the edit's own regeneration, ``except_intent``, does not count)."""
    rows = await session.execute(
        select(EditTurn).where(
            EditTurn.project_id == project_id,
            EditTurn.child_intent_id.is_not(None),
            EditTurn.feedback_id.is_not(None),
        )
    )
    kept = 0
    for turn in rows.scalars():
        if except_intent is not None and turn.child_intent_id == except_intent:
            continue
        feedback = await _feedback(session, turn)
        if feedback is not None and feedback.outcome == "pending":
            feedback.outcome = "kept"
            feedback.resolved_at = feedback.resolved_at or utcnow()
            kept += 1
    return kept


async def record_outcome(
    session: AsyncSession,
    turn: EditTurn,
    *,
    outcome: str | None,
    rating: str | None,
) -> EditFeedback | None:
    feedback = await _feedback(session, turn)
    if feedback is None:
        return None
    if outcome == "undone" and turn.child_intent_id:
        feedback.outcome = "undone"
        feedback.resolved_at = utcnow()
    if rating is not None:
        feedback.rating = rating
    return feedback


# ---------------------------------------------------------------------------------------------
# Project deletion: keep the anonymised pool, strip free text


def strip_project_text_sync(session: Session, salt: str, project_id: str) -> None:
    """Core statements on the session's connection (safe inside a flush)."""
    table = cast(Table, EditFeedback.__table__)
    project_ref = ref(salt, "project", project_id)
    conn = session.connection()
    rows = conn.execute(
        select(table.c.id, table.c.options).where(table.c.project_ref == project_ref)
    ).all()
    for row_id, options in rows:
        # option descriptions and reasons are free text too
        stripped = (
            [{k: v for k, v in o.items() if k not in ("description", "reason")} for o in options]
            if options
            else options
        )
        conn.execute(
            update(table)
            .where(table.c.id == row_id)
            .values(text=None, question=None, custom_answer=None, options=stripped)
        )
    # pooled objects already loaded in this session must not write the text back
    for obj in session.identity_map.values():
        if isinstance(obj, EditFeedback) and obj.project_ref == project_ref:
            session.expire(obj)


async def strip_project_text(session: AsyncSession, salt: str, project_id: str) -> None:
    """Strip the free text (edit text, question, option descriptions, custom answers) of a
    project's pooled records; the anonymised records themselves stay in the pool."""
    await session.run_sync(strip_project_text_sync, salt, project_id)


def install_project_delete_hook(salt: str) -> None:
    """Strip pooled text whenever a :class:`Project` is deleted through the ORM (idempotent)."""
    global _HOOK_SALT
    _HOOK_SALT = salt
    if not event.contains(Session, "before_flush", _before_flush):
        event.listen(Session, "before_flush", _before_flush)


_HOOK_SALT: str | None = None


def _before_flush(session: Session, _context: Any, _instances: Any) -> None:
    if _HOOK_SALT is None:
        return
    for obj in list(session.deleted):
        if isinstance(obj, Project):
            strip_project_text_sync(session, _HOOK_SALT, obj.id)


# ---------------------------------------------------------------------------------------------
# Training export and stats (the whole pool, across organisations)


def export_record(feedback: EditFeedback) -> dict[str, Any]:
    """One anonymised JSONL record (no ids beyond the salted hashes; restricted: no text)."""
    return {
        "schema": EXPORT_SCHEMA,
        "id": ref("export", "feedback", feedback.id)[:16],
        "created_at": iso(feedback.created_at),
        "org_ref": feedback.org_ref,
        "project_ref": feedback.project_ref,
        "user_ref": feedback.user_ref,
        "restricted": feedback.restricted,
        "text": None if feedback.restricted else feedback.text,
        "text_ref": feedback.text_ref,
        "ambiguity_class": feedback.ambiguity_class,
        "catalogue_digest": feedback.catalogue_digest,
        "reader": feedback.reader,
        "interpreted": feedback.interpreted,
        "follow_up_of": (
            ref("export", "feedback", feedback.follow_up_of)[:16] if feedback.follow_up_of else None
        ),
        "question": None if feedback.restricted else feedback.question,
        "options_shown": feedback.options_shown,
        "options": feedback.options,
        "chosen_option_id": feedback.chosen_option_id,
        "custom_answer": None if feedback.restricted else feedback.custom_answer,
        "applied": feedback.applied_patch,
        "outcome": feedback.outcome,
        "rating": feedback.rating,
    }


EXPORT_README = """# Pingala chat-edit feedback (training export)

`edits.jsonl`: one anonymised chat-edit interpretation per line, from the cross-organisation
pool (every organisation that has not opted out). For fine-tuning the edit reader and preference
learning over the options it offers. Schema `{schema}`.

Fields:

- `schema`: record layout version
- `id`: export id of the record (hash; stable across exports)
- `created_at`: when the edit was made (UTC)
- `org_ref`, `project_ref`, `user_ref`: salted hashes (counting and de-duplication only; no ids)
- `restricted`: from a restricted-confidentiality project: no free text in the record
- `text`: the designer's edit request (`null` when restricted or the project was deleted)
- `text_ref`: salted hash of the normalised text (duplicates across projects)
- `ambiguity_class`: density, openness, urbanity, greenery, walkability, cars, housing, size,
  height, streets or other
- `catalogue_digest`: digest of the editable-parameter catalogue the reader saw
- `reader`: who read it: `claude-code:*`, `gemini-*`, `rules:*` or `choice:pre-validated`
- `interpreted`: read by a language model
- `follow_up_of`: the record whose question this one answers in the designer's own words
- `question`: the clarifying question asked (`null` when restricted)
- `options_shown`, `options`: the options offered: `id`, `label`, `changes` (`[{{path, value}}]`
  final values), `disabled`, and for standard projects `description` / `reason`
- `chosen_option_id`: the option the designer picked
- `custom_answer`: the designer's own answer instead of an option (`null` when restricted)
- `applied`: the values the edit applied, `[{{path, value}}]`
- `outcome`: `kept` (a later edit, generation or export followed), `undone` (Undo), `pending`,
  `none` (nothing applied)
- `rating`: explicit thumbs `up` / `down`, if any

Preference pairs: for records with `options_shown`, the chosen option is preferred over the other
enabled options; `undone` marks the applied reading as rejected. Paths are Urban Parameter Schema
JSON pointers (`packages/schema`).
"""


async def export_pool(session: AsyncSession, out: Path, since: datetime | None = None) -> int:
    """Write ``edits.jsonl`` and ``README.md`` to ``out``; returns the record count."""
    query = select(EditFeedback).order_by(EditFeedback.created_at, EditFeedback.id)
    if since is not None:
        query = query.where(EditFeedback.created_at >= since)
    rows = (await session.execute(query)).scalars().all()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "edits.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for feedback in rows:
            fh.write(json.dumps(export_record(feedback), ensure_ascii=False) + "\n")
    (out / "README.md").write_text(
        EXPORT_README.format(schema=EXPORT_SCHEMA), encoding="utf-8", newline="\n"
    )
    return len(rows)


async def pool_stats(session: AsyncSession) -> dict[str, Any]:
    """Counts, option pick rates per ambiguity class and undo rate by reader."""
    rows = (await session.execute(select(EditFeedback))).scalars().all()
    by_class: dict[str, Counter[str]] = defaultdict(Counter)
    by_reader: dict[str, Counter[str]] = defaultdict(Counter)
    for f in rows:
        c = by_class[f.ambiguity_class]
        c["edits"] += 1
        if f.options_shown:
            c["asked"] += 1
            if f.chosen_option_id:
                c["picked"] += 1
                c[f"option:{f.chosen_option_id}"] += 1
            elif f.custom_answer is not None or f.resolved_at is not None:
                c["own_words"] += 1
        r = by_reader[f.reader]
        r["edits"] += 1
        if f.outcome in ("kept", "undone"):
            r["resolved"] += 1
            r[f.outcome] += 1
        if f.rating:
            r[f"rating:{f.rating}"] += 1
    return {
        "records": len(rows),
        "organisations": len({f.org_ref for f in rows}),
        "projects": len({f.project_ref for f in rows}),
        "restricted": sum(1 for f in rows if f.restricted),
        "classes": {
            name: {
                "edits": c["edits"],
                "asked": c["asked"],
                "pick_rate": round(c["picked"] / c["asked"], 3) if c["asked"] else None,
                "own_words_rate": round(c["own_words"] / c["asked"], 3) if c["asked"] else None,
                "picks": {k[7:]: v for k, v in sorted(c.items()) if k.startswith("option:")},
            }
            for name, c in sorted(by_class.items())
        },
        "readers": {
            name: {
                "edits": r["edits"],
                "kept": r["kept"],
                "undone": r["undone"],
                "undo_rate": round(r["undone"] / r["resolved"], 3) if r["resolved"] else None,
                "thumbs_up": r["rating:up"],
                "thumbs_down": r["rating:down"],
            }
            for name, r in sorted(by_reader.items())
        },
    }
