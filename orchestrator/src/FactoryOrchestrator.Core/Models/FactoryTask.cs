using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Models;

public class FactoryTask
{
    public Guid Id { get; set; }
    // The claim the task is currently owned under (tasks.claim_id): hydrated on every read,
    // NULL when the task is not Running under a claim. The scheduler sets it to the claim it
    // just made, so the run it starts records that claim. An internal ownership token, never
    // part of an API response.
    [JsonIgnore]
    public Guid? ClaimId { get; set; }
    // The Trigger firing whose run this task is (tasks.trigger_firing_id), else null. Such a task
    // is re-run by re-firing its Trigger, never by a requeue: the firing records one run and its
    // Trigger's runtime slot is held by that run, so a requeued second run would happen behind it.
    public Guid? TriggerFiringId { get; set; }
    public string Title { get; set; } = string.Empty;
    public string Description { get; set; } = string.Empty;
    public string Repo { get; set; } = string.Empty;
    public string? RepoUrl { get; set; }
    // Exact "name@version" of the Loop this task runs; the pin is cut when the run starts.
    public string? LoopRef { get; set; }
    // Loop parameter bindings as a JSON object; null when the Loop takes none.
    [JsonConverter(typeof(RawJsonStringConverter))]
    public string? LoopParamsJson { get; set; }
    public TaskPriority Priority { get; set; } = TaskPriority.Normal;
    public FactoryTaskStatus Status { get; set; } = FactoryTaskStatus.Queued;
    public DateTime CreatedAt { get; set; }
    public DateTime UpdatedAt { get; set; }

    // Project integration (nullable for backward compat)
    public Guid? ProjectId { get; set; }
    public string? ProjectName { get; set; }
    public Guid? GoalId { get; set; }
    public string CreatedBy { get; set; } = "human";
    public int? GithubIssueNumber { get; set; }
    public string? JiraIssueKey { get; set; }

    /// <summary>
    /// Phase scope for AllTasksCompletedGate counting. NULL for tasks created outside a
    /// walker phase context (Jira webhooks, legacy seeds) — those rows are excluded from
    /// per-phase counts rather than forced into a phantom phase.
    /// </summary>
    public PhaseName? PhaseName { get; set; }

    /// <summary>
    /// For revision runs: the existing PR branch to check out instead of creating a fresh
    /// branch from main. Set by the webhook handler when a reviewer requests changes.
    /// </summary>
    public string? SourceBranch { get; set; }

    /// <summary>
    /// Per-project sequential number used to build the Jira-style display key (e.g. BOOK-3).
    /// Null for tasks that have no project or pre-date migration 15.
    /// </summary>
    public int? TaskNumber { get; set; }

    /// <summary>
    /// Provenance link: the run that filed this task, if any. Null for human-created tasks.
    /// </summary>
    public Guid? SourceRunId { get; set; }

    /// <summary>
    /// Why the task ended Failed without a run (its loop could not be pinned); null otherwise.
    /// A task that failed inside a run carries its reason on the run, not here.
    /// </summary>
    public string? FailureReason { get; set; }
}
