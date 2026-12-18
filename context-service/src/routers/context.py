from fastapi import APIRouter, Request

from ..models import CompileRequest, CompiledContext

router = APIRouter()


@router.post("/context/compile", response_model=CompiledContext)
async def compile_context(request: Request, body: CompileRequest) -> CompiledContext:
    compiler = request.app.state.compiler
    return await compiler.compile(body)
