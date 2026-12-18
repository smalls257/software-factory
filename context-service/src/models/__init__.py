from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator, model_validator

from ..core.engines import provider_engines_problem
from .provider_auth import ProviderAuthStatus
from .secret_models import SecretRefBinding, SecretReq


# ── Memory domain model ───────────────────────────────────────────────────────

class MemoryType(str, Enum):
    FACT = "fact"
    DECISION = "decision"
    PATTERN = "pattern"
    LESSON = "lesson"
    ENTITY = "entity"
    RELATIONSHIP = "relationship"
    PREFERENCE = "preference"


class Scope(str, Enum):
    ORG = "org"
    PROJECT = "project"
    REPO = "repo"
    DIRECTORY = "directory"


class Memory(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    content: str
    memory_type: MemoryType
    scope: Scope
    scope_id: str
    provenance: dict = Field(default_factory=dict)
    confidence: float = 0.8
    valid_from: datetime = Field(default_factory=datetime.utcnow)
    valid_until: datetime | None = None
    version: int = 1
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    access_count: int = 0
    last_accessed_at: datetime | None = None
    qdrant_id: str | None = None


# ── API request / response models ─────────────────────────────────────────────

class TaskInfo(BaseModel):
    id: str
    title: str
    description: str = ""
    repo: str = ""
    directory_scope: str | None = None


class CompileRequest(BaseModel):
    agent_role: str
    task: TaskInfo
    project_id: str | None = None
    token_budget: int = 8000
    conversation_history: list[dict] = Field(default_factory=list)
    include_graph: bool = False  # Phase 2


class MemoryResult(BaseModel):
    id: str
    content: str
    memory_type: str
    scope: str
    confidence: float
    score: float
    source: str = "memory"
    signals: dict = Field(default_factory=dict)


class CompiledPayload(BaseModel):
    memories: list[MemoryResult]
    entities: list = Field(default_factory=list)      # Phase 2
    project_state: dict = Field(default_factory=dict)
    conversation_summary: str | None = None


class CompilationMetadata(BaseModel):
    tokens_used: int
    tokens_budget: int
    memories_included: int
    memories_excluded: int
    compilation_time_ms: int
    tokens_by_section: dict = Field(default_factory=dict)
    scoring_weights_used: dict = Field(default_factory=dict)


class CompiledContext(BaseModel):
    context_id: str
    compiled_payload: CompiledPayload
    metadata: CompilationMetadata


class ExtractRequest(BaseModel):
    run_id: str
    task_id: str
    agent_role: str
    project_id: str | None = None
    conversation: str
    result: dict = Field(default_factory=dict)
    context_id: str | None = None


class ExtractedMemoryItem(BaseModel):
    content: str
    type: str
    confidence: float = 0.8


class ExtractionResult(BaseModel):
    extraction_id: str = Field(default_factory=lambda: str(uuid4()))
    memories_created: list[MemoryResult]
    entities_created: int = 0   # Phase 2
    relationships_created: int = 0  # Phase 2
    processing_time_ms: int


class MemorySearchRequest(BaseModel):
    query: str
    scope_id: str | None = None
    memory_type: MemoryType | None = None
    k: int = 5
    min_confidence: float = 0.0


class CreateMemoryRequest(BaseModel):
    content: str
    memory_type: MemoryType
    scope: Scope
    scope_id: str
    confidence: float = 0.8
    provenance: dict = Field(default_factory=dict)


# ── Provider registry ──────────────────────────────────────────────────────────

# Context window is a property of the MODEL, not the provider (measured on the
# live box: qwen3.6-35b-a3b=262144, gemma-4-e4b=131072 under the same provider).
# A provider-wide PI_CONTEXT_WINDOW can only be correct for one model at a time,
# so each entry in available_models carries its own value.
class ProviderModelEntry(BaseModel):
    id: str
    context_window: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _accept_bare_id_string(cls, value):
        # Legacy/unmigrated rows store available_models as plain id strings —
        # tolerate that shape on read rather than crashing a deployment that
        # hasn't run the object-array migration yet (Silent Fallback guard:
        # tolerate the shape, never guess a context_window for it).
        if isinstance(value, str):
            return {"id": value}
        return value


class Provider(BaseModel):
    id: str
    display_name: str
    agent_provider: str
    base_url: str | None = None
    env_vars: dict = Field(default_factory=dict)
    available_models: list[ProviderModelEntry] = Field(default_factory=list)
    # Which engines serve this provider, keyed by engine id (design D3). Empty means none.
    engines: dict = Field(default_factory=dict)
    is_default: bool = False
    is_active: bool = True
    secret_refs: list[SecretRefBinding] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UpsertProviderRequest(BaseModel):
    display_name: str
    agent_provider: str
    base_url: str | None = None
    env_vars: dict = Field(default_factory=dict)
    available_models: list[ProviderModelEntry] = Field(default_factory=list)
    # None means "leave the stored engines alone": the Studio's provider form predates
    # engines, and a PUT that omitted the field must not erase an operator's engine blocks.
    engines: dict | None = None
    is_default: bool = False
    is_active: bool = True

    @field_validator("engines")
    @classmethod
    def _engines_must_be_storable(cls, value):
        problem = None if value is None else provider_engines_problem(value)
        if problem:
            raise ValueError(problem)
        return value


# ── Agent scoring profiles ─────────────────────────────────────────────────────

# Minimum window for a reasoning model to complete a multi-tool agent turn.
# Baseline: qwen3.6-35b-a3b measures ~23s per round trip.  A 5-tool chain
# lands at ~115s; 180s gives 55% headroom before the orchestrator raises
# TimeoutException.  Raise per-role in the DB when switching to a faster model.
_DEFAULT_AGENT_TURN_TIMEOUT_SECONDS = 180


class AgentScoringProfile(BaseModel):
    role: str
    display_name: str
    description: str = ""
    system_prompt: str = ""
    timeout_seconds: int = _DEFAULT_AGENT_TURN_TIMEOUT_SECONDS
    is_active: bool = True
    trigger_config: dict = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RoleModelBinding(BaseModel):
    """The model and provider a chat role runs on. Read-only: the profile contract does not write them."""
    role: str
    model: str | None = None
    provider: Provider | None = None


class AgentDefinition(BaseModel):
    """One row of the agents registry — the definition home for the `agent` kind.

    Every concept is optional at the model layer because a derived row may have
    had no source for it. None means "the source representation declared nothing";
    an empty dict means "declared, and empty". Collapsing those two would make an
    incomplete derivation indistinguishable from a deliberate blank.
    """
    namespace: str = "local"
    name: str
    version: int = 1
    description: str = ""
    prompt: dict | None = None
    params: list[dict] | None = None
    model_binding: dict | None = None
    skills: dict | None = None
    output_contract: dict | None = None
    execution_environment: dict | None = None
    derived_from: dict | None = None
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


class UpdateMemoryRequest(BaseModel):
    content: str | None = None
    confidence: float | None = None
    memory_type: MemoryType | None = None


class UpsertAgentProfileRequest(BaseModel):
    display_name: str
    description: str = ""
    system_prompt: str = ""
    timeout_seconds: int = _DEFAULT_AGENT_TURN_TIMEOUT_SECONDS
    is_active: bool = True
    trigger_config: dict = Field(default_factory=dict)


# ─── Platform Enums ────────────────────────────────────────────────────────

class NodeType(str, Enum):
    AGENT = "agent"
    ACTION = "action"
    EVALUATOR = "evaluator"
    GATE = "gate"


class GatePolicy(str, Enum):
    """A gate's declared posture when its own machinery fails to run.

    Distinct from a gate's pass/fail *check result* (gate_passed) — this is
    what happens when the gate node itself cannot execute (crash, timeout,
    unreachable tooling), not what happens when it runs and finds a defect.
    """
    FAIL_OPEN = "fail_open"
    FAIL_CLOSED = "fail_closed"
    ROUTE_TO_HUMAN = "route_to_human"


class FieldType(str, Enum):
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    ARRAY = "array"
    OBJECT = "object"


# ─── Catalog Models ────────────────────────────────────────────────────────

class StateFieldDef(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    field_type: FieldType
    description: str = ""
    constraints: dict[str, Any] = Field(default_factory=dict)
    default_value: Any = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class McpTransport(str, Enum):
    STDIO = "stdio"
    SSE = "sse"
    STREAMABLE_HTTP = "streamable_http"


class McpServer(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    description: str = ""
    transport: McpTransport
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env_vars: dict[str, str] = Field(default_factory=dict)
    url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    is_system: bool = False
    default_permissions: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class ToolDef(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    description: str = ""
    server_id: str = ""
    input_schema: dict[str, Any] | None = None
    permission_schema: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class CatalogNode(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    name: str
    version: int = 1
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    author: str = ""
    node_type: NodeType
    function_ref: str = ""
    reads: list[str] = Field(default_factory=list)
    writes: list[str] = Field(default_factory=list)
    operation_summary: str = ""
    source_code: str | None = None
    # With source_code and no function_ref this makes a script node the worker runs in the sandbox.
    runtime: str | None = None
    required_secrets: list[SecretReq] = Field(default_factory=list)
    # None means "not declared" — see GatePolicy. Must never default to a
    # policy value; the consumer decides what an undeclared gate does.
    gate_policy: GatePolicy | None = None
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class CatalogNodeVersion(BaseModel):
    catalog_node_id: str
    version: int
    config_snapshot: dict
    change_summary: str = ""
    created_at: datetime = Field(default_factory=datetime.utcnow)
    created_by: str = ""


class CreateCatalogNodeRequest(BaseModel):
    name: str
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    node_type: NodeType
    function_ref: str = ""
    reads: list[str] = Field(default_factory=list)
    writes: list[str] = Field(default_factory=list)
    operation_summary: str = ""
    source_code: str | None = None
    runtime: str | None = None
    required_secrets: list[SecretReq] = Field(default_factory=list)
    gate_policy: GatePolicy | None = None


class UpdateCatalogNodeRequest(BaseModel):
    # Accepted only so a kind change can be refused with 409; never applied.
    node_type: NodeType | None = None
    description: str | None = None
    tags: list[str] | None = None
    function_ref: str | None = None
    reads: list[str] | None = None
    writes: list[str] | None = None
    operation_summary: str | None = None
    source_code: str | None = None
    runtime: str | None = None
    required_secrets: list[SecretReq] | None = None
    gate_policy: GatePolicy | None = None
    change_summary: str = ""


# ─── Loop domain model (composition core, slice 3) ─────────────────────────

class LoopDefinition(BaseModel):
    """A publish request for one Loop version — POST /loops body.

    graph/params/outputs/repeat_config carry no default: an absent field means
    the source declared nothing, and None round-trips as None rather than as
    a fabricated `{}` or `[]` (migration 044's reasoning — a run-once Loop must
    stay distinguishable from a Loop that repeats with an empty policy).
    """
    namespace: str = "local"
    name: str
    description: str = ""
    graph: dict | list | None = None
    params: dict | list | None = None
    outputs: list | None = None
    repeat_config: dict | None = None
    execution_mode: str | None = None
    # Secrets the whole loop needs in its sandbox, by name; the worker supplies the values.
    required_secrets: list[SecretReq] | None = None
    author: str | None = None
    version: int | None = Field(default=None, ge=1)


class LoopVersion(BaseModel):
    """One immutable published version of a Loop — the row publish_loop_version returns."""
    id: str
    loop_id: str
    namespace: str = "local"
    name: str
    version: int
    graph: dict | list | None = None
    params: dict | list | None = None
    outputs: list | None = None
    repeat_config: dict | None = None
    content_hash: str
    author: str | None = None
    created_at: datetime | None = None


class Loop(BaseModel):
    """One row of the loops table — identity and metadata, no graph content."""
    id: str
    namespace: str = "local"
    name: str
    description: str = ""
    is_active: bool = True
    latest_version: int | None = None
    # Newest first. Versions are not always contiguous (an author may publish an explicit number),
    # so a picker must list these rather than count down from latest_version.
    published_versions: list[int] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ─── Pin domain model (composition core, slice 3) ───────────────────────────

class CutPinRequest(BaseModel):
    """POST /pins body. `loop` must be 'name@version' — an exact version,
    never a bare name — because a pin whose own loop version floated to
    "latest" would carry the same defect a latest-falling-back ref inside
    its closure would (spec's error-handling section)."""
    loop: str
    namespace: str = "local"
    params: dict = Field(default_factory=dict)
