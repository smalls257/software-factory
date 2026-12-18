from fastapi import APIRouter, HTTPException, Request
from pydantic import ValidationError

from ..implementations.agent_definition_repository import Err
from ..core.secret_view import declaration_problem, execution_environment_problem
from ..models import AgentDefinition, SecretReq
from ..models.agent_wire import AgentExecutionEnvironment, AgentSkills

router = APIRouter(prefix="/agent-definitions")


def _reject_bad_wire_shape(body: AgentDefinition) -> None:
    """422 naming the offending key, so a typo cannot be saved and then silently ignored."""
    for field, model in (("skills", AgentSkills), ("execution_environment", AgentExecutionEnvironment)):
        value = getattr(body, field)
        if value is None:
            continue
        try:
            model.model_validate(value)
        except ValidationError as exc:
            problems = "; ".join(f"{field}.{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())
            raise HTTPException(status_code=422, detail=problems) from exc


def _require_submit_contract(body: AgentDefinition) -> None:
    """A submit tool with no schema and no extension gives either engine nothing to validate
    the submission against. Legacy `pi_extension` stays accepted: the kit's published
    versions are immutable and must still publish into a fresh registry."""
    contract = body.output_contract or {}
    if not contract.get("submit_tool") or contract.get("schema"):
        return
    if (body.skills or {}).get("pi_extension"):
        return
    raise HTTPException(
        status_code=422,
        detail="output_contract.submit_tool needs output_contract.schema (or a legacy skills.pi_extension): "
        "the engine has nothing to validate the submission against",
    )


class AgentPublishRequest(AgentDefinition):
    """`version` omitted or null asks the server to number the publish (C9)."""

    version: int | None = None
    # Folded into execution_environment on publish: `agents` has no column for it and the
    # environment is already part of the agent's content, so a changed declaration is a new version.
    required_secrets: list[SecretReq] | None = None


def _reject_secret_problems(body: "AgentPublishRequest") -> None:
    declared = [d.model_dump() for d in body.required_secrets] if body.required_secrets is not None else None
    problem = declaration_problem(declared) or execution_environment_problem(body.execution_environment)
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _storable(body: "AgentPublishRequest") -> dict:
    definition = body.model_dump(exclude={"required_secrets"})
    if body.required_secrets:
        environment = {**(definition.get("execution_environment") or {}), "required_secrets": [d.model_dump() for d in body.required_secrets]}
        definition["execution_environment"] = environment
    return definition


def _require_model(body: AgentDefinition) -> None:
    """A pin cannot be cut for an agent that declares no model, so refuse it here, not at run time."""
    model = (body.model_binding or {}).get("model")
    if not model:
        raise HTTPException(status_code=422, detail="model_binding.model is required: an agent that declares no model cannot be pinned")


def _require_task_template(body: AgentDefinition) -> None:
    """Every attempt renders prompt.task_template; without it the run crashed mid-way
    with a template-library TypeError, so refuse the definition here instead."""
    template = (body.prompt or {}).get("task_template")
    if not isinstance(template, str) or not template.strip():
        raise HTTPException(status_code=422, detail="prompt.task_template is required: the runner renders it for every attempt")


@router.post("", response_model=AgentDefinition)
async def publish_agent_definition(body: AgentPublishRequest, request: Request):
    """Publish an agent: new content gets the next version; a published version never changes.

    A name@version is what pins refer to, so it must keep meaning one thing. Identical
    content returns the stored row; different content under an explicit existing version is a 409.
    """
    _reject_bad_wire_shape(body)
    _reject_secret_problems(body)
    _require_submit_contract(body)
    _require_model(body)
    _require_task_template(body)
    outcome = await request.app.state.agent_definition_repo.publish_agent_definition(_storable(body))
    if isinstance(outcome, Err):
        raise HTTPException(status_code=409, detail=outcome.error)
    return outcome.value


@router.put("/{name}/versions/{version}/model-binding", response_model=AgentDefinition)
async def bind_agent_model(name: str, version: int, binding: dict, request: Request, namespace: str = "local"):
    """Supply the model of a published version that declared none (409 if it already has one)."""
    if not str(binding.get("model") or "").strip():
        raise HTTPException(status_code=422, detail="model is required in the binding")
    outcome = await request.app.state.agent_definition_repo.bind_model(namespace, name, version, binding)
    if isinstance(outcome, Err):
        raise HTTPException(status_code=404 if outcome.error.startswith("not found") else 409, detail=outcome.error)
    return outcome.value


@router.get("", response_model=list[AgentDefinition])
async def list_agent_definitions(request: Request, namespace: str = "local"):
    repo = request.app.state.agent_definition_repo
    return await repo.list_agent_definitions(namespace)


@router.get("/{name}", response_model=AgentDefinition)
async def get_agent_definition(name: str, request: Request, namespace: str = "local", version: int | None = None):
    repo = request.app.state.agent_definition_repo
    row = await repo.get_agent_definition(name, namespace, version)
    if not row:
        raise HTTPException(status_code=404, detail=f"Agent definition '{namespace}/{name}' not found")
    return row
