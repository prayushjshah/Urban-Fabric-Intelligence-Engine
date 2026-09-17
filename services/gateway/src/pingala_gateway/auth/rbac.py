"""RBAC and tenant isolation.

- Not a member of the owning organisation → ``404 NOT_FOUND`` (existence is never revealed).
- Member with too low a role → ``403 FORBIDDEN``.
"""

from __future__ import annotations

from collections.abc import Collection

from pingala_common.errors import forbidden, not_found
from sqlalchemy.ext.asyncio import AsyncSession

from pingala_gateway.auth.context import Actor
from pingala_gateway.db.models import Project, ProjectResource
from pingala_gateway.db.session import set_tenant_context

ACTIONS = {"viewer": "view this", "editor": "change this project", "owner": "manage this project"}

RESOURCE_LABELS = {
    "site": "site",
    "intent": "design intent",
    "variant": "design variant",
    "job": "job",
    "export": "export",
    "fingerprint": "fingerprint",
}


async def require_role(session: AsyncSession, actor: Actor, project_id: str, role: str) -> Project:
    await set_tenant_context(session, actor.org_ids)
    project = await session.get(Project, project_id)
    if project is None or actor.role_in(project.org_id) is None:
        raise not_found("project")
    if not actor.has_role(project.org_id, role):
        raise forbidden(ACTIONS[role])
    return project


async def require_resource(
    session: AsyncSession,
    actor: Actor,
    resource_id: str,
    kinds: Collection[str],
    role: str,
) -> ProjectResource:
    await set_tenant_context(session, actor.org_ids)
    label = RESOURCE_LABELS[next(iter(kinds))]
    resource = await session.get(ProjectResource, resource_id)
    if resource is None or resource.kind not in kinds or actor.role_in(resource.org_id) is None:
        raise not_found(label)
    if not actor.has_role(resource.org_id, role):
        raise forbidden(ACTIONS[role])
    return resource


async def register_resource(
    session: AsyncSession,
    actor: Actor,
    *,
    resource_id: str,
    kind: str,
    org_id: str,
    source: str,
    project_id: str | None,
) -> ProjectResource:
    existing = await session.get(ProjectResource, resource_id)
    if existing is not None:
        return existing
    resource = ProjectResource(
        id=resource_id,
        kind=kind,
        org_id=org_id,
        project_id=project_id,
        source=source,
        created_by=actor.user_id,
    )
    session.add(resource)
    return resource
