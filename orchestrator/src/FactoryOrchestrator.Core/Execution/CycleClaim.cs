using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// What one atomic claim of a queued cycle hands a worker. ResumeNodeId is null on a cycle's
/// first pass; after a lost lease or a gate decision it is the node to continue from, so a
/// resumed cycle never repeats the nodes its checkpoints already cover.
/// </summary>
public sealed record CycleClaim(
    Guid RunId,
    int CycleNumber,
    Guid LeaseToken,
    DateTime LeaseExpiresAt,
    Guid TaskId,
    Guid PinId,
    string? ResumeNodeId,
    string StateJson,
    string CarryJson,
    string Repo,
    string? RepoUrl,
    string? SourceBranch,
    Guid? ProjectId,
    string Description,
    int? GithubIssueNumber,
    string? JiraIssueKey);

/// <summary>The immutable closure a run is pinned to, as the worker needs to walk it.</summary>
public sealed record PinSnapshot(Guid PinId, string ContentHash, string PinJson, string ClosureJson);

/// <summary>A claim plus everything the worker would otherwise have to fetch before its first node.</summary>
public sealed record ClaimedCycle(CycleClaim Claim, PinSnapshot Pin, IReadOnlyList<AgentRoleConfig> AgentConfig);
