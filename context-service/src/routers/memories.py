import logging

from fastapi import APIRouter, HTTPException, Request

from ..models import (
    CreateMemoryRequest,
    MemoryResult,
    MemorySearchRequest,
    UpdateMemoryRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/memories")


@router.post("", response_model=MemoryResult)
async def create_memory(request: Request, body: CreateMemoryRequest) -> MemoryResult:
    logger.info("create_memory: scope=%s, scope_id=%s", body.scope.value, body.scope_id)
    return await request.app.state.memory_curator.create_memory(body)


@router.get("/{memory_id}", response_model=MemoryResult)
async def get_memory(request: Request, memory_id: str) -> MemoryResult:
    logger.info("get_memory: memory_id=%s", memory_id)
    found = await request.app.state.memory_curator.get_memory(memory_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    return found


@router.put("/{memory_id}", response_model=MemoryResult)
async def update_memory(
    request: Request, memory_id: str, body: UpdateMemoryRequest,
) -> MemoryResult:
    logger.info("update_memory: memory_id=%s", memory_id)
    updated = await request.app.state.memory_curator.update_memory(memory_id, body)
    if updated is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    return updated


@router.delete("/{memory_id}", status_code=204)
async def delete_memory(request: Request, memory_id: str) -> None:
    logger.info("delete_memory: memory_id=%s", memory_id)
    deleted = await request.app.state.memory_curator.delete_memory(memory_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found")


@router.post("/search", response_model=list[MemoryResult])
async def search_memories(request: Request, body: MemorySearchRequest) -> list[MemoryResult]:
    logger.info("search_memories: scope_id=%s, k=%d", body.scope_id, body.k)
    return await request.app.state.memory_curator.search_memories(body)
