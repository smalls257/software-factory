using System.Text.Json;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// GitHub Actions workflow runs/jobs, deployments, and workflow_dispatch operations.
/// Composed inside <see cref="GitHubService"/> so <c>Program.cs</c> DI wiring stays unchanged.
/// </summary>
public static class GitHubActionsReadService
{
    public static async Task<IReadOnlyList<GitHubWorkflowRunDto>> ListWorkflowRunsAsync(
        GitHubService github, string repo, string? branch, string? status, int perPage, CancellationToken ct)
    {
        var url = $"/repos/{repo}/actions/runs?per_page={Math.Clamp(perPage, 1, 100)}";
        if (!string.IsNullOrWhiteSpace(branch)) url += $"&branch={Uri.EscapeDataString(branch)}";
        if (!string.IsNullOrWhiteSpace(status)) url += $"&status={Uri.EscapeDataString(status)}";
        var doc = await github.SendApiAsync<JsonElement>(HttpMethod.Get, url, null, ct);
        return ReadArray(doc, "workflow_runs").Select(ToRunDto).ToList();
    }

    public static async Task<IReadOnlyList<GitHubWorkflowJobDto>> ListWorkflowRunJobsAsync(
        GitHubService github, string repo, long runId, CancellationToken ct)
    {
        var doc = await github.SendApiAsync<JsonElement>(
            HttpMethod.Get, $"/repos/{repo}/actions/runs/{runId}/jobs?per_page=100", null, ct);
        return ReadArray(doc, "jobs").Select(ToJobDto).ToList();
    }

    public static async Task<IReadOnlyList<GitHubDeploymentDto>> ListDeploymentsAsync(
        GitHubService github, string repo, string? environment, int perPage, CancellationToken ct)
    {
        var url = $"/repos/{repo}/deployments?per_page={Math.Clamp(perPage, 1, 20)}";
        if (!string.IsNullOrWhiteSpace(environment)) url += $"&environment={Uri.EscapeDataString(environment)}";
        var items = await github.SendApiAsync<List<JsonElement>>(HttpMethod.Get, url, null, ct);
        return await Task.WhenAll(items.Select(el => EnrichDeploymentAsync(github, repo, el, ct)));
    }

    public static async Task<DispatchWorkflowResponse> DispatchWorkflowAsync(
        GitHubService github, string repo, string workflow, DispatchWorkflowRequest req, CancellationToken ct)
    {
        var encoded = Uri.EscapeDataString(workflow);
        object payload = req.Inputs is { Count: > 0 } ? new { @ref = req.Ref, inputs = req.Inputs } : new { @ref = req.Ref };
        await github.SendNoContentApiAsync(HttpMethod.Post, $"/repos/{repo}/actions/workflows/{encoded}/dispatches", payload, ct);
        return new DispatchWorkflowResponse(true, workflow, req.Ref);
    }

    private static async Task<GitHubDeploymentDto> EnrichDeploymentAsync(
        GitHubService github, string repo, JsonElement el, CancellationToken ct)
    {
        var id = el.GetProperty("id").GetInt64();
        var statuses = await github.SendApiAsync<List<JsonElement>>(
            HttpMethod.Get, $"/repos/{repo}/deployments/{id}/statuses?per_page=1", null, ct);
        var (state, targetUrl, statusDesc) = statuses.Count > 0
            ? (Str(statuses[0], "state"), Str(statuses[0], "target_url"), Str(statuses[0], "description"))
            : (null, null, null);
        return new GitHubDeploymentDto(
            id, Str(el, "sha") ?? "", Str(el, "ref") ?? "", Str(el, "task") ?? "deploy",
            Str(el, "environment") ?? "", Str(el, "description"), NestedStr(el, "creator", "login"),
            Str(el, "created_at") ?? "", Str(el, "updated_at") ?? "", Str(el, "statuses_url"),
            state, targetUrl, statusDesc);
    }

    private static GitHubWorkflowRunDto ToRunDto(JsonElement el) => new(
        el.GetProperty("id").GetInt64(), Str(el, "name") ?? "", Str(el, "display_title"),
        Num64(el, "workflow_id"), Str(el, "head_branch"), Str(el, "head_sha") ?? "",
        Str(el, "status") ?? "", Str(el, "conclusion"), Str(el, "event") ?? "",
        Num32(el, "run_number"), Num32(el, "run_attempt"), Str(el, "html_url") ?? "",
        Str(el, "created_at") ?? "", Str(el, "updated_at") ?? "", NestedStr(el, "actor", "login"));

    private static GitHubWorkflowJobDto ToJobDto(JsonElement el) => new(
        el.GetProperty("id").GetInt64(), Num64(el, "run_id"), Str(el, "name") ?? "",
        Str(el, "status") ?? "", Str(el, "conclusion"), Str(el, "started_at"), Str(el, "completed_at"),
        Str(el, "html_url"), Str(el, "runner_name"), ReadArray(el, "steps").Select(ToStepDto).ToList());

    private static GitHubWorkflowStepDto ToStepDto(JsonElement el) => new(
        Num32(el, "number"), Str(el, "name") ?? "", Str(el, "status") ?? "",
        Str(el, "conclusion"), Str(el, "started_at"), Str(el, "completed_at"));

    private static IEnumerable<JsonElement> ReadArray(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var arr) && arr.ValueKind == JsonValueKind.Array ? arr.EnumerateArray() : [];
    private static string? Str(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
    private static string? NestedStr(JsonElement el, string obj, string prop) =>
        el.TryGetProperty(obj, out var o) && o.ValueKind == JsonValueKind.Object ? Str(o, prop) : null;
    private static int Num32(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var v) && v.TryGetInt32(out var n) ? n : 0;
    private static long Num64(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var v) && v.TryGetInt64(out var n) ? n : 0;
}

public sealed record GitHubWorkflowRunDto(
    [property: JsonPropertyName("id")] long Id, [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("display_title")] string? DisplayTitle, [property: JsonPropertyName("workflow_id")] long WorkflowId,
    [property: JsonPropertyName("head_branch")] string? HeadBranch, [property: JsonPropertyName("head_sha")] string HeadSha,
    [property: JsonPropertyName("status")] string Status, [property: JsonPropertyName("conclusion")] string? Conclusion,
    [property: JsonPropertyName("event")] string Event, [property: JsonPropertyName("run_number")] int RunNumber,
    [property: JsonPropertyName("run_attempt")] int RunAttempt, [property: JsonPropertyName("html_url")] string HtmlUrl,
    [property: JsonPropertyName("created_at")] string CreatedAt, [property: JsonPropertyName("updated_at")] string UpdatedAt,
    [property: JsonPropertyName("actor")] string? Actor);

public sealed record GitHubWorkflowStepDto(
    [property: JsonPropertyName("number")] int Number, [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("status")] string Status, [property: JsonPropertyName("conclusion")] string? Conclusion,
    [property: JsonPropertyName("started_at")] string? StartedAt, [property: JsonPropertyName("completed_at")] string? CompletedAt);

public sealed record GitHubWorkflowJobDto(
    [property: JsonPropertyName("id")] long Id, [property: JsonPropertyName("run_id")] long RunId,
    [property: JsonPropertyName("name")] string Name, [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("conclusion")] string? Conclusion, [property: JsonPropertyName("started_at")] string? StartedAt,
    [property: JsonPropertyName("completed_at")] string? CompletedAt, [property: JsonPropertyName("html_url")] string? HtmlUrl,
    [property: JsonPropertyName("runner_name")] string? RunnerName, [property: JsonPropertyName("steps")] IReadOnlyList<GitHubWorkflowStepDto> Steps);

public sealed record GitHubDeploymentDto(
    [property: JsonPropertyName("id")] long Id, [property: JsonPropertyName("sha")] string Sha,
    [property: JsonPropertyName("ref")] string Ref, [property: JsonPropertyName("task")] string Task,
    [property: JsonPropertyName("environment")] string Environment, [property: JsonPropertyName("description")] string? Description,
    [property: JsonPropertyName("creator")] string? Creator, [property: JsonPropertyName("created_at")] string CreatedAt,
    [property: JsonPropertyName("updated_at")] string UpdatedAt, [property: JsonPropertyName("statuses_url")] string? StatusesUrl,
    [property: JsonPropertyName("state")] string? State, [property: JsonPropertyName("target_url")] string? TargetUrl,
    [property: JsonPropertyName("status_description")] string? StatusDescription);

public sealed record DispatchWorkflowRequest(
    [property: JsonPropertyName("ref")] string Ref,
    [property: JsonPropertyName("inputs")] IReadOnlyDictionary<string, string>? Inputs = null);

public sealed record DispatchWorkflowResponse(
    [property: JsonPropertyName("dispatched")] bool Dispatched,
    [property: JsonPropertyName("workflow")] string Workflow,
    [property: JsonPropertyName("ref")] string Ref);
