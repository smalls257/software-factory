from fastapi import APIRouter, Request

from ..models import ExtractRequest, ExtractionResult

router = APIRouter()


@router.post("/extract", response_model=ExtractionResult)
async def extract(request: Request, body: ExtractRequest) -> ExtractionResult:
    orchestrator = request.app.state.extraction_orchestrator
    return await orchestrator.extract(body)
