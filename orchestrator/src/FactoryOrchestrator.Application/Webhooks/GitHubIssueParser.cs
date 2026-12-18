using System.Text.Json;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Application.Webhooks;

/// <summary>
/// Parses GitHub <c>issues</c> webhook payloads (<c>opened</c> and <c>labeled</c> actions)
/// into <see cref="GitHubIssueEvent"/>s for Trigger intake. Never throws on malformed payloads
/// so webhook acknowledgment cannot be turned into a retry storm.
/// </summary>
public static class GitHubIssueParser
{
    public static GitHubIssueEvent? TryParse(JsonElement root) => TryParse(root, out _);

    /// <param name="problem">Set only when a tracked action (<c>opened</c>/<c>labeled</c>) had missing fields.</param>
    public static GitHubIssueEvent? TryParse(JsonElement root, out string? problem)
    {
        problem = null;
        var action = Text(root, "action");
        if (action is not ("opened" or "labeled"))
            return null;

        var repo = Text(Child(root, "repository"), "full_name");
        var issue = Child(root, "issue");
        var number = RawScalar(issue, "number");
        var title = Text(issue, "title");

        problem = FirstMissing(
            ("repository.full_name", repo),
            ("issue.number", number),
            ("issue.title", title));
        if (problem is not null)
            return null;

        return ToEvent(root, issue!.Value, (repo!, number!, title!), action);
    }

    private static GitHubIssueEvent ToEvent(
        JsonElement root, JsonElement issue, (string Repo, string Number, string Title) required, string action)
    {
        var body = Text(issue, "body") ?? "";
        var url = Text(issue, "html_url") ?? "";
        var label = Text(Child(root, "label"), "name") ?? FirstIssueLabel(issue) ?? "";
        var author = Text(Child(issue, "user"), "login") ?? "";
        var association = Text(issue, "author_association") ?? "";
        return new GitHubIssueEvent(required.Repo, required.Number, required.Title, body, url, label, action, author, association);
    }

    public static string? DedupeKey(JsonElement root)
    {
        var action = Text(root, "action");
        if (action is not ("opened" or "labeled"))
            return null;

        var issue = Child(root, "issue");
        var repo = Text(Child(root, "repository"), "full_name");
        var issueKey = ResolveIssueKey(issue, repo);
        if (issueKey is null)
            return null;

        if (action == "opened")
            return $"github-issue:{issueKey}:opened";

        var label = Text(Child(root, "label"), "name") ?? "";
        var updatedAt = Text(issue, "updated_at");
        return updatedAt is null
            ? $"github-issue:{issueKey}:labeled:{label}"
            : $"github-issue:{issueKey}:labeled:{label}:{updatedAt}";
    }

    private static string? ResolveIssueKey(JsonElement? issue, string? repo)
    {
        var id = RawScalar(issue, "id");
        if (id is not null) return id;
        var number = RawScalar(issue, "number");
        return repo is not null && number is not null ? $"{repo}#{number}" : null;
    }

    private static string? FirstIssueLabel(JsonElement? issue)
    {
        var labels = Child(issue, "labels");
        if (labels is not { ValueKind: JsonValueKind.Array })
            return null;
        foreach (var item in labels.Value.EnumerateArray())
        {
            var name = Text(item, "name");
            if (!string.IsNullOrEmpty(name))
                return name;
        }
        return null;
    }

    private static string? FirstMissing(params (string Name, string? Value)[] required)
    {
        var missing = required.Where(r => string.IsNullOrEmpty(r.Value)).Select(r => r.Name).ToList();
        return missing.Count == 0 ? null : $"missing or unreadable: {string.Join(", ", missing)}";
    }

    private static JsonElement? Child(JsonElement? parent, string name) =>
        parent is { ValueKind: JsonValueKind.Object } p && p.TryGetProperty(name, out var child) ? child : null;

    private static string? Text(JsonElement? parent, string name) =>
        Child(parent, name) is { ValueKind: JsonValueKind.String } s ? s.GetString() : null;

    private static string? RawScalar(JsonElement? parent, string name) => Child(parent, name) switch
    {
        { ValueKind: JsonValueKind.String } s => s.GetString(),
        { ValueKind: JsonValueKind.Number } n => n.GetRawText(),
        _ => null,
    };
}
