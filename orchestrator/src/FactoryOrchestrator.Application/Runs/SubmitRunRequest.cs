using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Application.Runs;

// Wire DTO. [JsonPropertyName] binds snake_case wire fields to PascalCase properties without
// touching the global JSON naming policy (which would break every other endpoint).

/// <summary>
/// Runs one Loop. Loop is the exact "name@version"; a bare name is rejected by the pin cut
/// itself (no latest-fallback), so that discipline lives in one place.
/// </summary>
public sealed record SubmitRunRequest(
    [property: JsonPropertyName("project")] string Project,
    [property: JsonPropertyName("task_id")] string? TaskId,
    [property: JsonPropertyName("task")] string? Task,
    [property: JsonPropertyName("repo")] string? Repo,
    [property: JsonPropertyName("loop")] string? Loop = null,
    [property: JsonPropertyName("namespace")] string Namespace = "local",
    [property: JsonPropertyName("params")] IReadOnlyDictionary<string, object?>? Params = null,
    [property: JsonPropertyName("sandbox_mode")] string? SandboxMode = null,
    [property: JsonPropertyName("github_issue_number")] int? GithubIssueNumber = null,
    [property: JsonPropertyName("jira_issue_key")] string? JiraIssueKey = null,
    [property: JsonPropertyName("engine")] string? Engine = null)
{
    /// The one place the separate SandboxMode and Engine fields become loop params. The task row
    /// stores these and the pin is cut from them, so a run's pin and its task cannot disagree about
    /// where it executes or on what engine (the worker reads both from the pin).
    public IReadOnlyDictionary<string, object?>? EffectiveLoopParams()
    {
        var sandboxMode = NormalizedOrNull(SandboxMode);
        var engine = NormalizedOrNull(Engine);
        if (Params is not { Count: > 0 } && sandboxMode is null && engine is null)
            return null;
        var merged = Params is { Count: > 0 }
            ? new Dictionary<string, object?>(Params)
            : new Dictionary<string, object?>();
        if (sandboxMode is not null)
            merged[PlacementParams.SandboxMode] = sandboxMode;
        if (engine is not null)
            merged[PlacementParams.Engine] = engine;
        return merged;
    }

    /// What the caller asked for, whether in the dedicated field or as a loop param of the same
    /// name (a project's slot overrides can carry one). The dedicated field wins, as it does in
    /// EffectiveLoopParams.
    public PlacementRequest PlacementRequestFor(Project project) => new(
        SandboxMode ?? PlacementParams.TextOf(Params, PlacementParams.SandboxMode),
        Engine ?? PlacementParams.TextOf(Params, PlacementParams.Engine),
        project.DefaultEngine,
        project.Name);

    private static string? NormalizedOrNull(string? value) =>
        string.IsNullOrWhiteSpace(value) ? null : value.Trim().ToLowerInvariant();
}
