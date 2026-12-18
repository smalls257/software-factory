using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Attachments;

// A tagged union rather than trigger_type + a free-form config dict: each variant names
// exactly the filter it needs, and the compiler — not a code reviewer — rejects a missing one.
[JsonPolymorphic(TypeDiscriminatorPropertyName = "kind")]
[JsonDerivedType(typeof(Manual), "manual")]
[JsonDerivedType(typeof(BranchMerge), "branch_merge")]
[JsonDerivedType(typeof(JiraTransition), "jira_transition")]
[JsonDerivedType(typeof(GitHubIssue), "github_issue")]
[JsonDerivedType(typeof(Cron), "cron")]
[JsonDerivedType(typeof(AlertWebhook), "alert_webhook")]
[JsonDerivedType(typeof(PullRequest), "pull_request")]
[JsonDerivedType(typeof(WorkflowRun), "workflow_run")]
public abstract record FiringSpec
{
    private FiringSpec() { }

    [JsonIgnore] public abstract string? EventKind { get; }
    [JsonIgnore] public abstract IReadOnlySet<string> SuppliedFields { get; }
    public abstract bool Matches(AttachmentEvent evt, string triggerRepo);

    /// Why a matching event must not start a run, or null. Only variants fed by text a stranger can
    /// write (issues, pull requests) refuse anyone; the rest are events the operator's own systems emit.
    public virtual string? UntrustedAuthorReason(AttachmentEvent evt) => null;

    public sealed record Manual : FiringSpec
    {
        public override string? EventKind => null;
        public override IReadOnlySet<string> SuppliedFields => new HashSet<string>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) => false;
    }

    public sealed record BranchMerge([property: JsonPropertyName("branch")] string Branch) : FiringSpec
    {
        public override string? EventKind => "branch_merge";
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<BranchMergeEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is BranchMergeEvent merge
            && string.Equals(merge.Repo, triggerRepo, StringComparison.OrdinalIgnoreCase)
            && merge.Branch == Branch;
    }

    public sealed record JiraTransition(
        [property: JsonPropertyName("project_key")] string ProjectKey,
        [property: JsonPropertyName("to_status")] string? ToStatus) : FiringSpec
    {
        public override string? EventKind => "jira_transition";
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<JiraTransitionEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is JiraTransitionEvent jira
            && string.Equals(jira.ProjectKey, ProjectKey, StringComparison.OrdinalIgnoreCase)
            && (ToStatus is null || string.Equals(jira.ToStatus, ToStatus, StringComparison.OrdinalIgnoreCase));
    }

    public sealed record GitHubIssue(
        [property: JsonPropertyName("label")] string? Label = null,
        [property: JsonPropertyName("action")] string? Action = null,
        [property: JsonPropertyName("allowed_authors")] IReadOnlyList<string>? AllowedAuthors = null) : FiringSpec
    {
        public override string? EventKind => "github_issue";
        public override string? UntrustedAuthorReason(AttachmentEvent evt) =>
            evt is GitHubIssueEvent issue ? AuthorTrust.UntrustedReason(issue.Author, issue.AuthorAssociation, AllowedAuthors) : null;
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<GitHubIssueEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is GitHubIssueEvent issue
            && string.Equals(issue.Repo, triggerRepo, StringComparison.OrdinalIgnoreCase)
            && (string.IsNullOrEmpty(Label) || string.Equals(issue.Label, Label, StringComparison.OrdinalIgnoreCase))
            && (string.IsNullOrEmpty(Action) || string.Equals(issue.Action, Action, StringComparison.OrdinalIgnoreCase));
    }

    public sealed record Cron(
        [property: JsonPropertyName("schedule")] string Schedule,
        [property: JsonPropertyName("timezone")] string? Timezone = null) : FiringSpec
    {
        public override string? EventKind => "cron";
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<CronTickEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is CronTickEvent tick
            && string.Equals(tick.Schedule, Schedule, StringComparison.Ordinal);
    }

    public sealed record AlertWebhook(
        [property: JsonPropertyName("source")] string? Source = null,
        [property: JsonPropertyName("severity")] string? Severity = null,
        [property: JsonPropertyName("service")] string? Service = null) : FiringSpec
    {
        public override string? EventKind => "alert_webhook";
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<AlertWebhookEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is AlertWebhookEvent alert
            && (string.IsNullOrEmpty(Source) || string.Equals(alert.Source, Source, StringComparison.OrdinalIgnoreCase))
            && (string.IsNullOrEmpty(Severity) || string.Equals(alert.Severity, Severity, StringComparison.OrdinalIgnoreCase))
            && (string.IsNullOrEmpty(Service) || string.Equals(alert.Service, Service, StringComparison.OrdinalIgnoreCase));
    }

    public sealed record PullRequest(
        [property: JsonPropertyName("action")] string? Action = null,
        [property: JsonPropertyName("base_branch")] string? BaseBranch = null,
        [property: JsonPropertyName("label")] string? Label = null,
        [property: JsonPropertyName("allowed_authors")] IReadOnlyList<string>? AllowedAuthors = null) : FiringSpec
    {
        public override string? EventKind => "pull_request";
        public override string? UntrustedAuthorReason(AttachmentEvent evt) =>
            evt is PullRequestEvent pr ? AuthorTrust.UntrustedReason(pr.Author, pr.AuthorAssociation, AllowedAuthors) : null;
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<PullRequestEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is PullRequestEvent pr
            && string.Equals(pr.Repo, triggerRepo, StringComparison.OrdinalIgnoreCase)
            && (string.IsNullOrEmpty(Action) || string.Equals(pr.Action, Action, StringComparison.OrdinalIgnoreCase))
            && (string.IsNullOrEmpty(BaseBranch) || string.Equals(pr.BaseBranch, BaseBranch, StringComparison.Ordinal))
            && (string.IsNullOrEmpty(Label) || string.Equals(pr.Label, Label, StringComparison.OrdinalIgnoreCase));
    }

    public sealed record WorkflowRun(
        [property: JsonPropertyName("workflow")] string? Workflow = null,
        [property: JsonPropertyName("conclusion")] string? Conclusion = null,
        [property: JsonPropertyName("branch")] string? Branch = null) : FiringSpec
    {
        public override string? EventKind => "workflow_run";
        public override IReadOnlySet<string> SuppliedFields => AttachmentEvent.FieldsOf<WorkflowRunEvent>();
        public override bool Matches(AttachmentEvent evt, string triggerRepo) =>
            evt is WorkflowRunEvent wf
            && string.Equals(wf.Repo, triggerRepo, StringComparison.OrdinalIgnoreCase)
            && (string.IsNullOrEmpty(Workflow) || string.Equals(wf.Workflow, Workflow, StringComparison.OrdinalIgnoreCase))
            && (string.IsNullOrEmpty(Conclusion) || string.Equals(wf.Conclusion, Conclusion, StringComparison.OrdinalIgnoreCase))
            && (string.IsNullOrEmpty(Branch) || string.Equals(wf.Branch, Branch, StringComparison.Ordinal));
    }
}
