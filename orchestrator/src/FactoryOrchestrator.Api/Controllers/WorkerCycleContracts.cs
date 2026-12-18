using System.Text.Json;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Api.Controllers;

// The factory-worker wire protocol. snake_case and explicit names on purpose: the Python
// worker is a separate deployable, so a rename here is a breaking change that must show in review.
// Object-valued fields are JsonElement so the orchestrator stores exactly what the worker sent.

public sealed record ClaimCycleBody(
    [property: JsonPropertyName("worker_id")] string WorkerId);

public sealed record ClaimedCycleResponse(
    [property: JsonPropertyName("run_id")] Guid RunId,
    [property: JsonPropertyName("cycle_number")] int CycleNumber,
    [property: JsonPropertyName("lease_token")] Guid LeaseToken,
    [property: JsonPropertyName("lease_expires_at")] DateTime LeaseExpiresAt,
    [property: JsonPropertyName("task_id")] Guid TaskId,
    [property: JsonPropertyName("pin_id")] Guid PinId,
    [property: JsonPropertyName("pin_content_hash")] string PinContentHash,
    [property: JsonPropertyName("pin")] JsonElement Pin,
    [property: JsonPropertyName("resume_node_id")] string? ResumeNodeId,
    [property: JsonPropertyName("state_json")] JsonElement StateJson,
    [property: JsonPropertyName("carry")] JsonElement Carry,
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("repo_url")] string? RepoUrl,
    [property: JsonPropertyName("source_branch")] string? SourceBranch,
    [property: JsonPropertyName("project_id")] Guid? ProjectId,
    [property: JsonPropertyName("description")] string Description,
    [property: JsonPropertyName("github_issue_number")] int? GithubIssueNumber,
    [property: JsonPropertyName("jira_issue_key")] string? JiraIssueKey,
    [property: JsonPropertyName("agent_config")] IReadOnlyList<AgentRoleResponse> AgentConfig);

public sealed record AgentRoleResponse(
    [property: JsonPropertyName("role")] string Role,
    [property: JsonPropertyName("display_name")] string DisplayName,
    [property: JsonPropertyName("system_prompt")] string SystemPrompt,
    [property: JsonPropertyName("timeout_seconds")] int TimeoutSeconds,
    [property: JsonPropertyName("is_active")] bool IsActive,
    [property: JsonPropertyName("trigger_config")] IReadOnlyDictionary<string, bool> TriggerConfig);

public sealed record LeaseBody(
    [property: JsonPropertyName("lease_token")] Guid LeaseToken);

public sealed record LeaseRenewalResponse(
    [property: JsonPropertyName("cancel_requested")] bool CancelRequested,
    [property: JsonPropertyName("lease_expires_at")] DateTime LeaseExpiresAt);

public sealed record CheckpointBody(
    [property: JsonPropertyName("lease_token")] Guid LeaseToken,
    [property: JsonPropertyName("node_id")] string NodeId,
    [property: JsonPropertyName("node_status")] string NodeStatus,
    [property: JsonPropertyName("output")] string? Output,
    [property: JsonPropertyName("started_at")] DateTime StartedAt,
    [property: JsonPropertyName("completed_at")] DateTime CompletedAt,
    [property: JsonPropertyName("commit_sha")] string? CommitSha,
    [property: JsonPropertyName("metadata")] JsonElement? Metadata,
    [property: JsonPropertyName("next_node_id")] string? NextNodeId,
    [property: JsonPropertyName("state_json")] JsonElement StateJson,
    [property: JsonPropertyName("pr_url")] string? PrUrl);

public sealed record SuspendGateBody(
    [property: JsonPropertyName("lease_token")] Guid LeaseToken,
    [property: JsonPropertyName("gate_node_id")] string GateNodeId,
    [property: JsonPropertyName("state_json")] JsonElement StateJson,
    [property: JsonPropertyName("pr_url")] string? PrUrl,
    [property: JsonPropertyName("message")] string? Message);

public sealed record CompleteBody(
    [property: JsonPropertyName("lease_token")] Guid LeaseToken,
    [property: JsonPropertyName("outcome")] string Outcome,
    [property: JsonPropertyName("error")] string? Error,
    [property: JsonPropertyName("failure_reason")] JsonElement? FailureReason,
    [property: JsonPropertyName("terminal_node")] string? TerminalNode,
    [property: JsonPropertyName("outputs")] JsonElement Outputs,
    [property: JsonPropertyName("agent_output")] string? AgentOutput,
    [property: JsonPropertyName("pr_url")] string? PrUrl,
    [property: JsonPropertyName("dropped_events")] int DroppedEvents,
    [property: JsonPropertyName("kept_sandbox")] KeptSandboxBody? KeptSandbox = null);

// What the worker marked for a person to take over; always sent, null when nothing was kept.
public sealed record KeptSandboxBody(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("expires_at")] DateTimeOffset ExpiresAt);

public sealed record CompleteResponse(
    [property: JsonPropertyName("decision")] string Decision,
    [property: JsonPropertyName("next_cycle")] int? NextCycle,
    [property: JsonPropertyName("final_status")] string? FinalStatus,
    [property: JsonPropertyName("reason")] string? Reason,
    // Only on a stop that answers a reported kept_sandbox: true = stored (a person can release it),
    // false = not stored (the worker must destroy it, nothing will); absent = nothing was reported.
    [property: JsonPropertyName("kept_sandbox_recorded"), JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    bool? KeptSandboxRecorded = null);

public sealed record WorkerErrorResponse(
    [property: JsonPropertyName("error")] string Error,
    [property: JsonPropertyName("detail")] string Detail);
