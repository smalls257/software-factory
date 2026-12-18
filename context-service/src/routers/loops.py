import logging

from fastapi import APIRouter, HTTPException, Request

from ..core.graph_structure import count_nodes
from ..core.loop_payload import normalize_loop_payload
from ..core.phase_routes import UnroutablePhase
from ..core.pin_resolver import (
    LoopCycleError,
    LoopNestingTooDeep,
    MalformedGraph,
    RefNotFound,
    ReservedSlotName,
    UndeclaredSlot,
    UnpinnedLifecycleRef,
    UnboundRequiredSlot,
    UnpinnedSlotDefault,
)
from ..implementations.loop_declared_publish import LoopVersionConflict
from ..implementations.loop_repository import RepeatWithoutOutputs, UnknownStateField, canonical_content_hash
from ..core.secret_view import declaration_problem
from ..models import Loop, LoopDefinition, LoopVersion

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/loops")

_PUBLISH_REJECTIONS = (
    UnknownStateField,
    RepeatWithoutOutputs,
    LoopNestingTooDeep,
    MalformedGraph,
    RefNotFound,
    UnpinnedLifecycleRef,
    UnpinnedSlotDefault,
    ReservedSlotName,
    UndeclaredSlot,
    UnroutablePhase,
)


def _refuse_bad_declarations(body: LoopDefinition) -> None:
    declared = None if body.required_secrets is None else [d.model_dump() for d in body.required_secrets]
    if problem := declaration_problem(declared):
        raise HTTPException(status_code=422, detail=problem)


@router.post("", response_model=LoopVersion)
async def publish_loop_version(body: LoopDefinition, request: Request):
    """Publish a new Loop version. The registry's only write path.

    Deliberately no PUT and no DELETE: a Loop is a definition tier, and a
    definition tier is immutable and versioned — every publish is a new,
    content-addressed row (migration 044). Argo's WorkflowTemplate conflates
    a workflow's definition with the thing instantiated from it, so editing a
    template in place can mutate a running adoption's definition out from
    under it. Adding an edit-in-place verb here would reintroduce exactly that
    problem. A change belongs in a new version, not an edit of an old one.

    Publish-time gates can reject the body outright — a `graph` whose shape
    no walker can defend against (task 4c's `MalformedGraph`: a non-list
    `edges`, an edge that is neither a pair nor a dict, a condition that
    isn't a dict, a non-list `and`/`or`, a `nodes`/`phases` entry that is
    neither a ref string nor `{"ref": str}`), a literal lifecycle ref that
    is not pinned to an exact version, a `${slot}` placeholder naming an
    undeclared slot, a ref-typed slot default that is not pinned (Fable
    ruling #2: "publish validates grammar, cut resolves" — never a
    system-chosen version, at any moment), an unknown `.outputs(...)` name
    (D6, against the `state_fields` registry), a `.repeat()` that declares no
    `.outputs()` (slice 5 Fork 5: a repeat loop with nothing to carry resets
    every cycle and converges on nothing), or a `loop_ref()` nesting
    chain deeper than the design's depth cap of 3 (D5). All surface as 422s
    naming what failed, matching /pins's precedent for an unresolvable ref:
    a bad request against the registry's current state, not a server
    defect.
    """
    _refuse_bad_declarations(body)
    payload = normalize_loop_payload(body.model_dump())
    try:
        return await request.app.state.loop_repo.publish_loop_version(payload)
    except _PUBLISH_REJECTIONS as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LoopVersionConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/validate", response_model=dict)
async def validate_loop_definition(body: LoopDefinition, request: Request):
    """Run every publish gate plus a pin preview, and write nothing.

    Lets the Studio tell an author a loop is unpublishable before they publish,
    using the same gates publish runs (`check_definition`) rather than a copy.
    """
    _refuse_bad_declarations(body)
    payload = normalize_loop_payload(body.model_dump())
    try:
        await request.app.state.loop_repo.check_definition(payload)
        await _preview_resolution(request, payload)
    except (*_PUBLISH_REJECTIONS, LoopCycleError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _validation_summary(payload)


def _validation_summary(payload: dict) -> dict:
    return {
        "content_hash": canonical_content_hash(payload),
        "node_count": count_nodes(payload.get("graph") or {}),
    }


async def _preview_resolution(request: Request, payload: dict) -> None:
    """Cut a throwaway pin so a ref that will not resolve fails now, not at run time."""
    unpublished = {**payload, "id": None, "version": payload.get("version") or 0}
    try:
        await request.app.state.pin_repo.preview_pin(unpublished, payload.get("namespace", "local"), {})
    except UnboundRequiredSlot as exc:
        # Slots are bound per run, so a loop with required slots cannot be previewed here.
        logger.info("validate: pin preview skipped for loop %s: %s", payload.get("name"), exc)


@router.get("", response_model=list[Loop])
async def list_loops(request: Request, namespace: str = "local"):
    repo = request.app.state.loop_repo
    return await repo.list_loops(namespace)


@router.get("/{name}", response_model=LoopVersion)
async def get_loop_version(name: str, request: Request, namespace: str = "local", version: int | None = None):
    repo = request.app.state.loop_repo
    row = await repo.get_loop_version(name, namespace, version)
    if not row:
        raise HTTPException(status_code=404, detail=f"Loop '{namespace}/{name}' not found")
    return row
