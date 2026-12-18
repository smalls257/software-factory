using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Application.Runs;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// GitHub connection status, repo discovery, and issue work-tracking operations.
/// Composed inside <see cref="GitHubService"/> so <c>Program.cs</c> DI wiring stays unchanged.
/// </summary>
public static class GitHubIssuesService
{
    public static async Task<GitHubStatusResponse> GetStatusAsync(GitHubService github, CancellationToken ct)
    {
        var mode = github.GetAuthMode();
        try
        {
            return mode == "pat"
                ? await ProbePatStatusAsync(github, ct)
                : await ProbeAppStatusAsync(github, mode, ct);
        }
        catch (Exception ex) when (ex is InvalidOperationException or HttpRequestException)
        {
            return new GitHubStatusResponse(false, mode, Error: ex.Message);
        }
    }

    private static async Task<GitHubStatusResponse> ProbePatStatusAsync(GitHubService github, CancellationToken ct)
    {
        var user = await github.SendApiAsync<JsonElement>(HttpMethod.Get, "/user", null, ct);
        var login = ReadString(user, "login");
        return new GitHubStatusResponse(true, "pat", Login: login);
    }

    private static async Task<GitHubStatusResponse> ProbeAppStatusAsync(
        GitHubService github, string mode, CancellationToken ct)
    {
        var page = await github.SendApiAsync<JsonElement>(
            HttpMethod.Get, "/installation/repositories?per_page=1", null, ct);
        int? repoCount = page.TryGetProperty("total_count", out var countEl) && countEl.TryGetInt32(out var c)
            ? c
            : null;
        return new GitHubStatusResponse(true, mode, RepoCount: repoCount);
    }

    public static async Task<IReadOnlyList<GitHubRepoSummary>> ListReposAsync(
        GitHubService github, CancellationToken ct)
    {
        if (github.GetAuthMode() == "pat")
        {
            var repos = await github.SendApiAsync<List<JsonElement>>(
                HttpMethod.Get, "/user/repos?per_page=100&sort=updated", null, ct);
            return repos.Select(ToRepoSummary).ToList();
        }

        var page = await github.SendApiAsync<JsonElement>(
            HttpMethod.Get, "/installation/repositories?per_page=100", null, ct);
        if (!page.TryGetProperty("repositories", out var arr) || arr.ValueKind != JsonValueKind.Array)
            return [];
        return arr.EnumerateArray().Select(ToRepoSummary).ToList();
    }

    public static async Task<IReadOnlyList<GitHubIssueDto>> ListIssuesAsync(
        GitHubService github, string repo, string state, string? labels, CancellationToken ct)
    {
        var url = $"/repos/{repo}/issues?state={Uri.EscapeDataString(state)}&per_page=100";
        if (!string.IsNullOrWhiteSpace(labels))
            url += $"&labels={Uri.EscapeDataString(labels)}";

        var items = await github.SendApiAsync<List<JsonElement>>(HttpMethod.Get, url, null, ct);
        return items
            .Where(el => !el.TryGetProperty("pull_request", out _))
            .Select(ToIssueDto)
            .ToList();
    }

    public static async Task<GitHubIssueDto> GetIssueAsync(
        GitHubService github, string repo, int number, CancellationToken ct)
    {
        var el = await github.SendApiAsync<JsonElement>(HttpMethod.Get, $"/repos/{repo}/issues/{number}", null, ct);
        return ToIssueDto(el);
    }

    public static Task<GitHubIssueCommentDto> PostCommentAsync(
        GitHubService github, string repo, int number, string body, CancellationToken ct) =>
        github.SendApiAsync<GitHubIssueCommentDto>(
            HttpMethod.Post, $"/repos/{repo}/issues/{number}/comments", new { body }, ct);

    public static async Task<GitHubIssueDto> UpdateIssueAsync(
        GitHubService github, string repo, int number, UpdateIssueRequest req, CancellationToken ct)
    {
        var el = await github.SendApiAsync<JsonElement>(
            HttpMethod.Patch, $"/repos/{repo}/issues/{number}",
            new { state = req.State, labels = req.Labels }, ct);
        return ToIssueDto(el);
    }

    public static SubmitRunRequest BuildRunRequest(string repo, GitHubIssueDto issue, RunIssueRequest req) =>
        new(
            Project: req.Project,
            TaskId: null,
            Task: FormatIssueDescription(issue.Number, issue.Title, issue.Body),
            Repo: repo,
            Loop: req.Loop,
            Params: req.Params,
            SandboxMode: req.SandboxMode,
            GithubIssueNumber: issue.Number,
            Engine: req.Engine);

    public static string FormatIssueDescription(int number, string title, string? body) =>
        string.IsNullOrWhiteSpace(body)
            ? $"#{number}: {title}"
            : $"#{number}: {title}\n\n{body}";

    private static GitHubRepoSummary ToRepoSummary(JsonElement el) => new(
        FullName: ReadString(el, "full_name") ?? "",
        DefaultBranch: ReadString(el, "default_branch") ?? "main",
        Private: el.TryGetProperty("private", out var p) && p.ValueKind == JsonValueKind.True,
        HtmlUrl: ReadString(el, "html_url") ?? "");

    private static GitHubIssueDto ToIssueDto(JsonElement el) => new(
        Number: el.GetProperty("number").GetInt32(),
        Title: ReadString(el, "title") ?? "",
        Body: ReadString(el, "body"),
        State: ReadString(el, "state") ?? "open",
        Labels: ReadLabels(el),
        HtmlUrl: ReadString(el, "html_url") ?? "",
        User: ReadUser(el),
        CreatedAt: ReadString(el, "created_at") ?? "",
        UpdatedAt: ReadString(el, "updated_at") ?? "");

    private static IReadOnlyList<GitHubIssueLabel> ReadLabels(JsonElement el)
    {
        if (!el.TryGetProperty("labels", out var labelsEl) || labelsEl.ValueKind != JsonValueKind.Array)
            return [];
        return labelsEl.EnumerateArray()
            .Select(l => new GitHubIssueLabel(ReadString(l, "name") ?? "", ReadString(l, "color")))
            .Where(l => !string.IsNullOrEmpty(l.Name))
            .ToList();
    }

    private static GitHubIssueUser? ReadUser(JsonElement el)
    {
        if (!el.TryGetProperty("user", out var u) || u.ValueKind != JsonValueKind.Object)
            return null;
        var login = ReadString(u, "login");
        return string.IsNullOrEmpty(login) ? null : new GitHubIssueUser(login, ReadString(u, "avatar_url"));
    }

    private static string? ReadString(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var val) && val.ValueKind == JsonValueKind.String ? val.GetString() : null;
}

public sealed record GitHubStatusResponse(
    [property: JsonPropertyName("connected")] bool Connected,
    [property: JsonPropertyName("mode")] string Mode,
    [property: JsonPropertyName("login")] string? Login = null,
    [property: JsonPropertyName("repo_count")] int? RepoCount = null,
    [property: JsonPropertyName("error")] string? Error = null);

public sealed record GitHubRepoSummary(
    [property: JsonPropertyName("full_name")] string FullName,
    [property: JsonPropertyName("default_branch")] string DefaultBranch,
    [property: JsonPropertyName("private")] bool Private,
    [property: JsonPropertyName("html_url")] string HtmlUrl);

public sealed record GitHubIssueLabel([property: JsonPropertyName("name")] string Name, [property: JsonPropertyName("color")] string? Color = null);
public sealed record GitHubIssueUser([property: JsonPropertyName("login")] string Login, [property: JsonPropertyName("avatar_url")] string? AvatarUrl = null);

public sealed record GitHubIssueDto(
    [property: JsonPropertyName("number")] int Number,
    [property: JsonPropertyName("title")] string Title,
    [property: JsonPropertyName("body")] string? Body,
    [property: JsonPropertyName("state")] string State,
    [property: JsonPropertyName("labels")] IReadOnlyList<GitHubIssueLabel> Labels,
    [property: JsonPropertyName("html_url")] string HtmlUrl,
    [property: JsonPropertyName("user")] GitHubIssueUser? User,
    [property: JsonPropertyName("created_at")] string CreatedAt,
    [property: JsonPropertyName("updated_at")] string UpdatedAt);

public sealed record GitHubIssueCommentDto([property: JsonPropertyName("id")] long Id, [property: JsonPropertyName("html_url")] string HtmlUrl, [property: JsonPropertyName("body")] string Body);
public sealed record PostIssueCommentRequest([property: JsonPropertyName("body")] string Body);
public sealed record UpdateIssueRequest([property: JsonPropertyName("state")] string? State = null, [property: JsonPropertyName("labels")] IReadOnlyList<string>? Labels = null);
public sealed record RunIssueRequest([property: JsonPropertyName("project")] string Project, [property: JsonPropertyName("loop")] string Loop, [property: JsonPropertyName("params")] IReadOnlyDictionary<string, object?>? Params = null, [property: JsonPropertyName("post_comment")] bool PostComment = false, [property: JsonPropertyName("sandbox_mode")] string? SandboxMode = null, [property: JsonPropertyName("engine")] string? Engine = null);
public sealed record RunIssueResponse([property: JsonPropertyName("run_id")] Guid RunId, [property: JsonPropertyName("task_id")] Guid TaskId, [property: JsonPropertyName("dashboard_url")] string DashboardUrl, [property: JsonPropertyName("issue_number")] int IssueNumber);
