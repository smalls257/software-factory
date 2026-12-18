import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ..core.phase_routes import UnroutablePhase
from ..core.pin_resolver import (
    LoopCycleError,
    LoopNestingTooDeep,
    RefNotFound,
    UnboundRequiredSlot,
    UnpinnedBoundValue,
    UnresolvedRepeatBudget,
)
from ..core.secret_view import present_closure
from ..implementations.pin_engine_snapshot import EngineRefusal
from ..models import CutPinRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/pins")

_RESOLUTION_FAILURES = (
    UnboundRequiredSlot,
    UnresolvedRepeatBudget,
    RefNotFound,
    UnpinnedBoundValue,
    LoopCycleError,
    LoopNestingTooDeep,
    UnroutablePhase,
)


@router.post("", response_model=dict)
async def cut_pin(body: CutPinRequest, request: Request, dry_run: bool = False):
    """Cut or preview (`dry_run=true`) a pin from an exact `name@version` loop ref."""
    logger.info("cut_pin: loop=%s namespace=%s dry_run=%s", body.loop, body.namespace, dry_run)
    name, version = _parse_loop_ref(body.loop)
    loop_repo = request.app.state.loop_repo
    loop_version = await loop_repo.get_loop_version(name, body.namespace, version)
    if loop_version is None:
        logger.warning("cut_pin: loop not found namespace=%s loop=%s@%d", body.namespace, name, version)
        raise HTTPException(status_code=404, detail=f"Loop '{body.namespace}/{name}@{version}' not found")

    pin_repo = request.app.state.pin_repo
    action = pin_repo.preview_pin if dry_run else pin_repo.cut_pin
    try:
        return await action(loop_version, body.namespace, body.params)
    except EngineRefusal as exc:
        return _engine_refusal_response(exc)
    except _RESOLUTION_FAILURES as exc:
        raise _pin_resolution_error_to_http(exc) from exc


@router.get("/{pin_id}", response_model=dict)
async def get_pin(pin_id: str, request: Request):
    logger.info("get_pin: pin_id=%s", pin_id)
    repo = request.app.state.pin_repo
    row = await repo.get_pin(pin_id)
    if not row:
        logger.warning("get_pin: pin not found pin_id=%s", pin_id)
        raise HTTPException(status_code=404, detail=f"Pin '{pin_id}' not found")
    return {**row, "closure": present_closure(row.get("closure"))}


def _engine_refusal_response(exc: EngineRefusal) -> JSONResponse:
    """422 whose `detail` stays a string like every other cut failure, plus a stable `code`
    the orchestrator can branch on without parsing the message."""
    logger.warning("cut_pin: engine refused (%s): %s", exc.code, exc)
    return JSONResponse(status_code=422, content={"detail": str(exc), "code": exc.code})


def _pin_resolution_error_to_http(exc: Exception) -> HTTPException:
    detail = f"unresolved ref: {exc}" if isinstance(exc, RefNotFound) else str(exc)
    logger.warning("cut_pin: closure validation failed (%s): %s", type(exc).__name__, detail)
    return HTTPException(status_code=422, detail=detail)


def _parse_loop_ref(loop_ref: str) -> tuple[str, int]:
    name, _, version = loop_ref.partition("@")
    if not version or not version.isdigit():
        logger.warning("cut_pin: invalid loop ref '%s'", loop_ref)
        raise HTTPException(
            status_code=422,
            detail=f"loop must be 'name@version' with an exact version, got '{loop_ref}'",
        )
    return name, int(version)
