using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// Pure payload extraction and review-comment formatting for inbound webhooks.
/// </summary>
internal static class WebhookPayloads
{
    internal sealed record JiraIssueFields(
        string IssueKey, string Summary, string Description, string Status, string IssueType, string JiraProjectKey);

    internal sealed record MergedPr(string Repo, string BaseBranch, string MergeSha);

    internal sealed record ReviewFeedbackContext(
        string RepoName, int PrNumber, string HeadRef, string Reviewer, string ReviewBody, string ReviewerAssociation = "");

    public static JiraIssueFields ParseJiraIssueFields(JsonElement root)
    {
        if (!root.TryGetProperty("issue", out var issue))
            return new("", "", "", "", "", "");

        var issueKey = GetStringProp(issue, "key") ?? "";
        if (string.IsNullOrEmpty(issueKey) || !issue.TryGetProperty("fields", out var fields))
            return new(issueKey, "", "", "", "", "");

        return new JiraIssueFields(
            issueKey,
            GetStringProp(fields, "summary") ?? "",
            GetStringProp(fields, "description") ?? "",
            GetNestedStringProp(fields, "status", "name") ?? "",
            GetNestedStringProp(fields, "issuetype", "name") ?? "",
            GetNestedStringProp(fields, "project", "key") ?? "");
    }

    public static (WorkflowRunEvent Event, string DedupeKey, string Subject)? TryParseWorkflowRun(JsonElement root)
    {
        var repo = GetNestedStringProp(root, "repository", "full_name");
        if (!root.TryGetProperty("workflow_run", out var wf) || wf.ValueKind != JsonValueKind.Object || string.IsNullOrEmpty(repo))
            return null;
        var runId = GetScalarProp(wf, "id");
        if (string.IsNullOrEmpty(runId)) return null;

        var action = GetStringProp(root, "action") ?? "";
        var conclusion = GetStringProp(wf, "conclusion") ?? "";
        var attempt = GetScalarProp(wf, "run_attempt") ?? "1";
        var evt = new WorkflowRunEvent(
            repo, runId, GetStringProp(wf, "name") ?? "", action,
            GetStringProp(wf, "status") ?? "", conclusion,
            GetStringProp(wf, "head_branch") ?? "", GetStringProp(wf, "head_sha") ?? "", GetStringProp(wf, "html_url") ?? "");
        return (evt, $"github-wf:{repo}:{runId}:{attempt}:{action}:{conclusion}", $"{repo}#wf-{runId}");
    }

    public static (PullRequestEvent Event, string DedupeKey, string Subject)? TryParsePullRequestTrigger(JsonElement root)
    {
        var repo = GetNestedStringProp(root, "repository", "full_name");
        var action = GetStringProp(root, "action");
        if (string.IsNullOrEmpty(repo) || string.IsNullOrEmpty(action) || !root.TryGetProperty("pull_request", out var pr))
            return null;
        var number = GetScalarProp(pr, "number");
        if (string.IsNullOrEmpty(number)) return null;
        var headSha = GetNestedStringProp(pr, "head", "sha") ?? "";
        var evt = new PullRequestEvent(
            repo, number, GetStringProp(pr, "title") ?? "", GetStringProp(pr, "body") ?? "",
            GetStringProp(pr, "html_url") ?? "", action, GetNestedStringProp(pr, "head", "ref") ?? "",
            GetNestedStringProp(pr, "base", "ref") ?? "", headSha,
            GetNestedStringProp(pr, "user", "login") ?? "", GetNestedStringProp(root, "label", "name") ?? "",
            GetStringProp(pr, "author_association") ?? "");
        return (evt, $"github-pr:{repo}#{number}:{action}:{headSha}", $"{repo}#{number}");
    }

    public static MergedPr? ParseMerge(JsonElement root, JsonElement pr)
    {
        if (!(pr.TryGetProperty("merged", out var m) && m.GetBoolean())) return null;
        var baseBranch = GetNestedStringProp(pr, "base", "ref");
        var mergeSha = GetStringProp(pr, "merge_commit_sha");
        var repoFullName = GetNestedStringProp(root, "repository", "full_name");
        return baseBranch is null || mergeSha is null || repoFullName is null
            ? null
            : new MergedPr(repoFullName, baseBranch, mergeSha);
    }

    public static ReviewFeedbackContext ExtractReviewContext(JsonElement root, JsonElement review)
    {
        var pr = root.GetProperty("pull_request");
        return new ReviewFeedbackContext(
            GetNestedStringProp(root, "repository", "full_name") ?? "",
            pr.GetProperty("number").GetInt32(),
            GetNestedStringProp(pr, "head", "ref") ?? "",
            GetNestedStringProp(review, "user", "login") ?? "unknown",
            GetStringProp(review, "body") ?? "",
            GetStringProp(review, "author_association") ?? "");
    }

    public static bool ShouldProcessAgentReview(ReviewFeedbackContext ctx)
    {
        if (!ctx.HeadRef.StartsWith("agent/")) return false;
        if (!AuthorTrust.IsTrustedAssociation(ctx.ReviewerAssociation)) return false;
        var botLogin = Environment.GetEnvironmentVariable("GITHUB_BOT_LOGIN") ?? "software-factory-agents[bot]";
        return !string.Equals(ctx.Reviewer, botLogin, StringComparison.OrdinalIgnoreCase);
    }

    public static string BuildFeedbackReason(
        string reviewer, string reviewBody, IReadOnlyList<PrReviewComment> lineComments)
    {
        var sb = new StringBuilder();
        sb.Append($"Changes requested by @{reviewer}");
        if (!string.IsNullOrWhiteSpace(reviewBody)) { sb.AppendLine(":"); sb.AppendLine(reviewBody.Trim()); }
        else sb.AppendLine();

        AppendInlineComments(sb, lineComments);
        return sb.ToString().TrimEnd();
    }

    private static void AppendInlineComments(StringBuilder sb, IReadOnlyList<PrReviewComment> lineComments)
    {
        // A comment on a public PR can come from anyone, and this text becomes the agent's instructions.
        var insiderComments = lineComments.Where(c => AuthorTrust.IsTrustedAssociation(c.AuthorAssociation)).ToList();
        if (insiderComments.Count == 0) return;
        sb.AppendLine().AppendLine("Inline review comments:");
        foreach (var c in insiderComments)
        {
            sb.AppendLine($"- {c.Path}:{c.Line}");
            foreach (var line in c.Body.Split('\n'))
                sb.AppendLine($"    {line.TrimEnd()}");
        }
    }

    public static (string? Action, string? Repo, int? PrNumber) ExtractLogFields(JsonElement root)
    {
        var action = GetStringProp(root, "action");
        var repo = GetNestedStringProp(root, "repository", "full_name");
        int? prNumber = root.TryGetProperty("pull_request", out var pr)
            && pr.TryGetProperty("number", out var n) && n.TryGetInt32(out var parsed)
                ? parsed : null;
        return (action, repo, prNumber);
    }

    public static string ClassifyOkResult(string eventType, string? action) =>
        eventType switch
        {
            "pull_request" => action is "opened" or "reopened" or "closed" or "synchronize" or "labeled" ? "ok" : "ignored:action-not-tracked",
            "issues" => action is "opened" or "labeled" ? "ok" : "ignored:action-not-tracked",
            "workflow_run" or "pull_request_review" => "ok",
            _ => "ignored:event-not-tracked",
        };

    public static string? GetStringProp(JsonElement obj, string prop) =>
        obj.TryGetProperty(prop, out var val) && val.ValueKind == JsonValueKind.String ? val.GetString() : null;

    public static string? GetNestedStringProp(JsonElement obj, string outer, string inner) =>
        obj.TryGetProperty(outer, out var nested) && nested.ValueKind == JsonValueKind.Object ? GetStringProp(nested, inner) : null;

    public static string? GetScalarProp(JsonElement obj, string prop) =>
        obj.TryGetProperty(prop, out var val)
            ? val.ValueKind switch { JsonValueKind.String => val.GetString(), JsonValueKind.Number => val.GetRawText(), _ => null }
            : null;
}
