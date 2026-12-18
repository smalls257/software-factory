using System.Text.Json;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Application.Attachments;

/// Jira sends a transition as jira:issue_updated with a changelog item on the "status"
/// field. No status item means the update was not a transition.
///
/// This runs after the legacy Jira handling has already acted, so it must never throw: an
/// exception becomes a 5xx, the sender retries, and the legacy path runs twice. Any payload
/// shape it cannot read is "not a transition", with the reason returned for the caller to log.
public static class JiraTransitionParser
{
    public static JiraTransitionEvent? TryParse(JsonElement root) => TryParse(root, out _);

    /// <param name="problem">Set only when a status change was present but unreadable; null for an ordinary non-transition update.</param>
    public static JiraTransitionEvent? TryParse(JsonElement root, out string? problem)
    {
        problem = null;
        var status = StatusChange(root);
        if (status is null) return null;
        var from = Text(status.Value, "fromString");
        var to = Text(status.Value, "toString");
        var issue = Child(root, "issue");
        var fields = issue is null ? null : Child(issue.Value, "fields");
        var projectKey = fields is null ? null : Text(Child(fields.Value, "project"), "key");
        var issueKey = Text(issue, "key");
        problem = FirstMissing(("changelog status item fromString", from), ("changelog status item toString", to),
            ("issue.key", issueKey), ("issue.fields.project.key", projectKey));
        if (problem is not null) return null;
        return new JiraTransitionEvent(projectKey!, issueKey!, from!, to!, Text(fields, "summary") ?? "");
    }

    /// Null when no stable key can be formed; the caller then skips intake, because a
    /// firing without a dedupe key would fire again on every sender retry.
    public static string? DedupeKey(JsonElement root)
    {
        var issueId = RawScalar(Child(root, "issue"), "id");
        var timestamp = RawScalar(root, "timestamp");
        return issueId is null || timestamp is null ? null : $"jira:{issueId}:{timestamp}";
    }

    private static JsonElement? StatusChange(JsonElement root)
    {
        var items = Child(Child(root, "changelog"), "items");
        if (items is not { ValueKind: JsonValueKind.Array }) return null;
        foreach (var item in items.Value.EnumerateArray())
            if (Text(item, "field") == "status")
                return item;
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

    // Jira ids are strings in practice but numeric in some payloads; accept both.
    private static string? RawScalar(JsonElement? parent, string name) => Child(parent, name) switch
    {
        { ValueKind: JsonValueKind.String } s => s.GetString(),
        { ValueKind: JsonValueKind.Number } n => n.GetRawText(),
        _ => null,
    };
}
