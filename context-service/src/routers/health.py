from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..config import settings

router = APIRouter()


@router.get("/health")
async def health(request: Request):
    return {"status": "ok", "service": "context-service", "stack_role": settings.stack_role}


@router.get("/health/migrations")
async def migrations_status(request: Request):
    """Report the applied-migration ledger head so peers can order their boot.

    status='applied' with a count once _apply_migrations has recorded the ledger;
    status='pending' before the lifespan runner sets it. Peers wait for 'applied'
    rather than racing on depends_on: service_started.
    """
    applied = getattr(request.app.state, "migrations_applied", None)
    if applied is None:
        return {"status": "pending"}
    return {"status": "applied", "migrations_applied": applied}


@router.get("/health/library")
async def library_status(request: Request):
    """Serve the boot result; 503 when degraded so probes and operators both see it."""
    status = getattr(request.app.state, "library_status", None)
    if status is None:
        return JSONResponse(status_code=503, content={"status": "pending"})
    return JSONResponse(status_code=503 if status.status == "degraded" else 200, content=status.to_dict())
