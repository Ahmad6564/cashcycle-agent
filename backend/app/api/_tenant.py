"""Shared tenant resolution for the API routers (blueprint §11, security §14).

Phase 4A ships a *minimal* multi-tenant hook: clients may pass an ``X-Tenant-ID``
header to scope every request to that tenant; if the header is absent, the
request falls back to the demo's single default tenant (the first one seeded).
This matches the single-tenant demo today and gives the React UI a straight
upgrade path.

**This is not production auth.** It carries no signature, no bearer check, and
no per-user scoping. Before production, replace :func:`get_tenant_id` with an
auth dependency that extracts the tenant from a verified JWT (or
session cookie) and that rejects any ``X-Tenant-ID`` header the token does not
cover. The dependency's call sites (every router) do not need to change — only
the body of this function does.
"""

from __future__ import annotations

import uuid

from fastapi import Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.orchestrator.service import get_default_tenant_id

_TENANT_HEADER = "X-Tenant-ID"


async def get_tenant_id(
    session: AsyncSession = Depends(get_session),
    x_tenant_id: str | None = Header(default=None, alias=_TENANT_HEADER),
) -> uuid.UUID:
    """Return the tenant id for this request; 404 if none can be resolved."""
    if x_tenant_id:
        try:
            tenant_id = uuid.UUID(x_tenant_id)
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=400, detail=f"Invalid {_TENANT_HEADER} header."
            ) from exc
        from app.core.models import Tenant

        exists = await session.get(Tenant, tenant_id)
        if exists is None:
            raise HTTPException(
                status_code=404, detail=f"Tenant {tenant_id} not found."
            )
        return tenant_id

    fallback = await get_default_tenant_id(session)
    if fallback is None:
        raise HTTPException(
            status_code=404,
            detail=(
                "No tenant found. Pass an X-Tenant-ID header or run `make seed`."
            ),
        )
    return fallback


__all__ = ["get_tenant_id"]
