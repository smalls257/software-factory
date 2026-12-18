using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Application.Projects;

/// <summary>
/// Pure JQL generator for per-project Jira intake filters (Buffer — zero I/O).
/// Quotes and escapes every literal operand so JQL reserved words (IN, ON, AS),
/// hyphens (Sub-task), spaces, and embedded quotes never corrupt or inject clauses.
/// </summary>
public static class JiraIntakeJqlBuilder
{
    public static Result<string> Build(string? projectKey, JiraIntakeFilter? filter = null)
    {
        if (string.IsNullOrWhiteSpace(projectKey))
            return Result.Failure<string>("jira_project_key is required");

        var clauses = new List<string> { $"project = {Quote(projectKey.Trim())}" };
        if (filter is not null)
            AppendFilterClauses(clauses, filter);

        return $"{string.Join(" AND ", clauses)} ORDER BY created DESC";
    }

    private static void AppendFilterClauses(List<string> clauses, JiraIntakeFilter filter)
    {
        AppendInClause(clauses, "issuetype", "in", filter.IssueTypes);
        AppendInClause(clauses, "status", "in", filter.Statuses);

        if (!string.IsNullOrWhiteSpace(filter.ParentEpic))
            clauses.Add($"parent = {Quote(filter.ParentEpic.Trim())}");

        AppendInClause(clauses, "labels", "in", filter.IncludeLabels);
        AppendInClause(clauses, "labels", "not in", filter.ExcludeLabels);
    }

    private static void AppendInClause(
        List<string> clauses, string field, string op, IEnumerable<string>? values)
    {
        if (values is null) return;
        var cleaned = values
            .Where(v => !string.IsNullOrWhiteSpace(v))
            .Select(v => v.Trim())
            .Distinct()
            .Select(Quote)
            .ToList();

        if (cleaned.Count > 0)
            clauses.Add($"{field} {op} ({string.Join(", ", cleaned)})");
    }

    public static string Quote(string raw)
    {
        var sanitized = raw
            .Replace("\\", "\\\\")
            .Replace("\"", "\\\"")
            .Replace("\r", " ")
            .Replace("\n", " ");
        return $"\"{sanitized}\"";
    }
}
