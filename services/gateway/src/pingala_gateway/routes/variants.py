"""Design options (US4): the options gallery for a generation job, and promoting one option to the
working design (T135).

- ``GET /generations/{jobId}/options``: scores and facts of an options study's variants (no
  geometry), best first, while it runs and when it is done. Listed variants become addressable
  through ``GET /variants/{id}`` straight away, so the gallery can fill in progressively.
- ``POST /variants/{variantId}/promote``: make an option the working design. An option is its
  base intent with a few parameters moved (``DesignVariant.option.params``, RFC-0008; variants
  from before UPS 1.3.0 carry them in ``metrics.block_metrics.option``);
  promoting makes the working intent's parameters equal to the option's through a normal intent
  edit (so Undo, history and later edits work as usual), confirms it, and records a version.
"""

from __future__ import annotations

import copy
from typing import Any

from fastapi import APIRouter
from pingala_common.errors import PingalaError
from pingala_common.jsonpatch import PatchError, resolve
from pydantic import BaseModel, Field

from pingala_gateway.auth.rbac import register_resource, require_resource
from pingala_gateway.db.models import Version
from pingala_gateway.routes.design import _variant
from pingala_gateway.routes.resume import record_for
from pingala_gateway.state import ActorDep, SessionDep, StateDep

router = APIRouter(tags=["design"])

#: Where an option records the parameter values it was made with: ``DesignVariant.option``
#: (RFC-0008), and for one release also the old carrier ``metrics.block_metrics.option``.
OPTION_KEY = "option"
#: Intent parameter groups a promotion makes equal to the option's (locks stay the designer's).
PARAM_GROUPS = (
    "headline",
    "precedents",
    "network",
    "mobility",
    "blocks",
    "massing",
    "attractors",
    "street_edge",
    "facade",
    "open_space",
    "feel_targets",
)


class PromoteRequest(BaseModel):
    """``intent_id``: the current working intent to change (defaults to the variant's own)."""

    intent_id: str | None = Field(default=None, min_length=1)


def option_of(variant: dict[str, Any]) -> dict[str, Any]:
    """The option's provenance: the typed ``option`` first, else the old carrier."""
    typed = variant.get(OPTION_KEY)
    if isinstance(typed, dict) and typed:
        return typed
    legacy = (variant.get("metrics", {}).get("block_metrics") or {}).get(OPTION_KEY)
    return legacy if isinstance(legacy, dict) else {}


def option_intent(base: dict[str, Any], option: dict[str, Any]) -> dict[str, Any]:
    """The intent an option was generated from: its base intent with the option's values."""
    label = str(option.get("label") or "this option")
    desired = copy.deepcopy(base)
    for pointer, value in sorted((option.get("params") or {}).items()):
        try:
            node = resolve(desired, pointer)
        except PatchError:
            continue
        if not isinstance(node, dict):
            continue
        node["value"] = value
        node.setdefault("provenance", {"source": "default"})
        node["provenance"]["note"] = f"Set by {label}, chosen from the design options."
    return desired


def promotion_patch(target: dict[str, Any], desired: dict[str, Any]) -> list[dict[str, Any]]:
    """JSON Patch that makes ``target``'s parameters equal to the option's intent."""
    return [
        {"op": "replace", "path": f"/{group}", "value": desired[group]}
        for group in PARAM_GROUPS
        if group in desired and target.get(group) != desired[group]
    ]


@router.get("/generations/{job_id}/options")
async def list_options(
    job_id: str, actor: ActorDep, session: SessionDep, state: StateDep
) -> dict[str, Any]:
    resource = await require_resource(session, actor, job_id, ["job"], "viewer")
    if resource.source != "generator":
        raise PingalaError("NOT_FOUND", "That task isn't a set of design options.")
    listing: dict[str, Any] = await state.modules["generator"].get(f"/generations/{job_id}/options")
    for option in listing.get("options", []):
        await register_resource(
            session,
            actor,
            resource_id=option["variant_id"],
            kind="variant",
            org_id=resource.org_id,
            source=resource.source,
            project_id=resource.project_id,
        )
    await session.commit()
    return listing


@router.post("/variants/{variant_id}/promote")
async def promote_variant(
    variant_id: str,
    actor: ActorDep,
    session: SessionDep,
    state: StateDep,
    body: PromoteRequest | None = None,
) -> dict[str, Any]:
    """Make an option the working design: the working intent gets exactly the parameters the
    option was generated with, so its geometry and any later edit stay consistent. Switching
    between options of one set is just another promotion of the current working intent."""
    resource, variant = await _variant(state, session, actor, variant_id, "editor")
    await require_resource(session, actor, variant["intent_id"], ["intent"], "viewer")
    target_id = (body.intent_id if body else None) or variant["intent_id"]
    target_resource = await require_resource(session, actor, target_id, ["intent"], "editor")
    if target_resource.project_id != resource.project_id:
        raise PingalaError(
            "VALIDATION_FAILED",
            "That design belongs to a different project. Open the project it was made in.",
        )
    intents = state.modules["intent"]
    option = option_of(variant)
    base: dict[str, Any] = await intents.get(f"/intents/{variant['intent_id']}")
    target: dict[str, Any] = (
        base if target_id == variant["intent_id"] else await intents.get(f"/intents/{target_id}")
    )
    patch = promotion_patch(target, option_intent(base, option))
    label = str(option.get("label") or "the chosen design")
    if target["status"] == "superseded":
        raise PingalaError(
            "CONFLICT",
            "Your design changed since then, so this option can't be applied to that version. "
            "Try again from your latest design.",
        )
    if patch:
        child: dict[str, Any] = await intents.post(
            f"/intents/{target_id}/edits",
            json={"patch": patch, "actor_user_id": actor.user_id},
        )
        await register_resource(
            session,
            actor,
            resource_id=child["id"],
            kind="intent",
            org_id=resource.org_id,
            source="intent",
            project_id=resource.project_id,
        )
        intent: dict[str, Any] = await intents.post(f"/intents/{child['id']}/confirm")
    elif target["status"] != "confirmed":
        intent = await intents.post(f"/intents/{target_id}/confirm")
    else:
        intent = target
    if resource.project_id is not None:
        session.add(
            Version(
                project_id=resource.project_id,
                org_id=resource.org_id,
                label=f"Chose {label}",
                snapshot={"intent_id": intent["id"], "variant_id": variant_id, "locks": []},
                created_by=actor.user_id,
            )
        )
        # the chosen option is the working design (T043: the project reopens on it)
        await record_for(
            session,
            resource.project_id,
            step="refine",
            intent_id=intent["id"],
            variant_id=variant_id,
        )
    await session.commit()
    return {
        "intent": intent,
        "variant": {**variant, "status": "promoted"},
        "change_summary": f"Now working on {label}.",
    }
