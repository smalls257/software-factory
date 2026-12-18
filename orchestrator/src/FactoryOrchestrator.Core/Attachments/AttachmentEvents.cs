using System.Reflection;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Attachments;

/// An event a Trigger can fire on. The JSON property names are the single source of the
/// field names bindings may reference: SuppliedFields and Fields() both read them, so the
/// set a binding is validated against cannot drift from the set a firing carries.
public abstract record AttachmentEvent([property: JsonIgnore] string SourceKey)
{
    [JsonIgnore] public abstract string Kind { get; }

    public IReadOnlyDictionary<string, string> Fields() =>
        GetType().GetProperties()
            .Select(p => (Name: p.GetCustomAttribute<JsonPropertyNameAttribute>()?.Name, Value: p.GetValue(this) as string))
            .Where(f => f.Name is not null && f.Value is not null)
            .ToDictionary(f => f.Name!, f => f.Value!);

    public static IReadOnlySet<string> FieldsOf<T>() where T : AttachmentEvent =>
        typeof(T).GetProperties()
            .Select(p => p.GetCustomAttribute<JsonPropertyNameAttribute>()?.Name)
            .OfType<string>()
            .ToHashSet();
}

public sealed record BranchMergeEvent(
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("branch")] string Branch,
    [property: JsonPropertyName("commit_sha")] string CommitSha) : AttachmentEvent(Repo)
{
    public override string Kind => "branch_merge";
}

public sealed record JiraTransitionEvent(
    [property: JsonPropertyName("project_key")] string ProjectKey,
    [property: JsonPropertyName("issue_key")] string IssueKey,
    [property: JsonPropertyName("from_status")] string FromStatus,
    [property: JsonPropertyName("to_status")] string ToStatus,
    [property: JsonPropertyName("summary")] string Summary) : AttachmentEvent(ProjectKey)
{
    public override string Kind => "jira_transition";
}

public sealed record GitHubIssueEvent(
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("issue_number")] string IssueNumber,
    [property: JsonPropertyName("issue_title")] string IssueTitle,
    [property: JsonPropertyName("issue_body")] string IssueBody,
    [property: JsonPropertyName("issue_url")] string IssueUrl,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("action")] string Action,
    [property: JsonPropertyName("author")] string Author = "",
    [property: JsonPropertyName("author_association")] string AuthorAssociation = "") : AttachmentEvent(Repo)
{
    public override string Kind => "github_issue";
}

public sealed record CronTickEvent(
    [property: JsonPropertyName("trigger_id")] string TriggerId,
    [property: JsonPropertyName("schedule")] string Schedule,
    [property: JsonPropertyName("fired_at")] string FiredAt) : AttachmentEvent($"cron:{TriggerId}")
{
    public override string Kind => "cron";
}

public sealed record AlertWebhookEvent(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("alert_name")] string AlertName,
    [property: JsonPropertyName("severity")] string Severity,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("service")] string Service,
    [property: JsonPropertyName("summary")] string Summary,
    [property: JsonPropertyName("alert_url")] string AlertUrl) : AttachmentEvent(Source)
{
    public override string Kind => "alert_webhook";
}

public sealed record PullRequestEvent(
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("pr_number")] string PrNumber,
    [property: JsonPropertyName("pr_title")] string PrTitle,
    [property: JsonPropertyName("pr_body")] string PrBody,
    [property: JsonPropertyName("pr_url")] string PrUrl,
    [property: JsonPropertyName("action")] string Action,
    [property: JsonPropertyName("head_branch")] string HeadBranch,
    [property: JsonPropertyName("base_branch")] string BaseBranch,
    [property: JsonPropertyName("head_sha")] string HeadSha,
    [property: JsonPropertyName("author")] string Author,
    [property: JsonPropertyName("label")] string Label,
    [property: JsonPropertyName("author_association")] string AuthorAssociation = "") : AttachmentEvent(Repo)
{
    public override string Kind => "pull_request";
}

public sealed record WorkflowRunEvent(
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("run_id")] string RunId,
    [property: JsonPropertyName("workflow")] string Workflow,
    [property: JsonPropertyName("action")] string Action,
    [property: JsonPropertyName("status")] string Status,
    [property: JsonPropertyName("conclusion")] string Conclusion,
    [property: JsonPropertyName("branch")] string Branch,
    [property: JsonPropertyName("head_sha")] string HeadSha,
    [property: JsonPropertyName("html_url")] string HtmlUrl) : AttachmentEvent(Repo)
{
    public override string Kind => "workflow_run";
}
