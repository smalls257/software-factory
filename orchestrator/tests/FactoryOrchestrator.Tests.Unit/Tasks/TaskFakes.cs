using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

/// The tasks table and its queue as one in-memory store, shaped like TaskRepository + TaskQueue
/// (they share the table in production). Members no test path reaches throw, so a test that
/// strays onto an unmodelled transition fails loudly instead of reading a made-up answer.
public sealed class InMemoryTaskStore : ITaskRepository, ITaskQueueQuery, ITaskDependencyGraph, ITaskQueue
{
    private readonly Dictionary<Guid, FactoryTask> _tasks = new();
    private readonly List<(Guid TaskId, Guid DependsOn)> _dependencies = [];

    public int MaxConcurrency { get; init; } = 10;
    public IReadOnlyCollection<FactoryTask> All => _tasks.Values;

    public FactoryTask Seed(FactoryTaskStatus status, Guid? claimId = null, Guid? triggerFiringId = null)
    {
        var task = new FactoryTask
        {
            Id = Guid.NewGuid(), Title = "seeded", Repo = "acme/api", LoopRef = "build@1",
            Status = status, ClaimId = claimId, TriggerFiringId = triggerFiringId,
        };
        _tasks[task.Id] = task;
        return task;
    }

    public FactoryTask Get(Guid id) => _tasks[id];

    public Task<Maybe<FactoryTask>> GetByIdAsync(Guid id, CancellationToken ct = default) =>
        Task.FromResult(_tasks.TryGetValue(id, out var task) ? Maybe.From(task) : Maybe<FactoryTask>.None);

    public Task<IReadOnlyList<FactoryTask>> ListAsync(FactoryTaskStatus? status = null, string? repo = null, Guid? projectId = null,
        string? title = null, int? limit = null, int? offset = null, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<FactoryTask>>(_tasks.Values.Where(t => status is null || t.Status == status).ToList());

    public Task<FactoryTask> CreateAsync(FactoryTask task, CancellationToken ct = default)
    {
        task.Id = Guid.NewGuid();
        _tasks[task.Id] = task;
        return Task.FromResult(task);
    }

    public async Task<Result<FactoryTask, Guid>> PlanAsync(
        FactoryTask task, IReadOnlyList<Guid> dependsOn, TaskOrdering ordering, CancellationToken ct = default)
    {
        var duplicate = _tasks.Values.FirstOrDefault(t => task.GithubIssueNumber is not null
            && t.ProjectId == task.ProjectId && t.Repo == task.Repo && t.GithubIssueNumber == task.GithubIssueNumber);
        if (duplicate is not null) return duplicate.Id;
        await CreateAsync(task, ct);
        await AddDependenciesAsync(task.Id, dependsOn, ct);
        return task;
    }

    public Task<IReadOnlyList<FactoryTask>> GetQueuedUnblockedAsync(CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<FactoryTask>>(_tasks.Values.Where(t => t.Status == FactoryTaskStatus.Queued).ToList());

    public Task<int> GetQueuedCountAsync(CancellationToken ct = default) =>
        Task.FromResult(_tasks.Values.Count(t => t.Status == FactoryTaskStatus.Queued));

    public Task AddDependenciesAsync(Guid taskId, IReadOnlyList<Guid> dependsOn, CancellationToken ct = default)
    {
        _dependencies.AddRange(dependsOn.Select(d => (taskId, d)));
        return Task.CompletedTask;
    }

    public IReadOnlyList<Guid> DependenciesOf(Guid taskId) => _dependencies.Where(d => d.TaskId == taskId).Select(d => d.DependsOn).ToList();

    public Task<TaskClaimState?> GetClaimStateAsync(Guid taskId, CancellationToken ct = default) =>
        Task.FromResult(_tasks.TryGetValue(taskId, out var t) ? new TaskClaimState(t.Status, t.ClaimId) : (TaskClaimState?)null);

    public Task EnqueueAsync(Guid taskId, CancellationToken ct = default)
    {
        if (_tasks.TryGetValue(taskId, out var task) && task.Status == FactoryTaskStatus.Hold)
            task.Status = FactoryTaskStatus.Queued;
        return Task.CompletedTask;
    }

    public Task<RunSlotClaim> TryClaimRunSlotAsync(Guid taskId, Guid claimId, CancellationToken ct = default)
    {
        var task = _tasks[taskId];
        if (task.Status != FactoryTaskStatus.Queued)
            return Task.FromResult(RunSlotClaim.NoLongerQueued);
        if (_tasks.Values.Count(t => t.Status == FactoryTaskStatus.Running) >= MaxConcurrency)
            return Task.FromResult(RunSlotClaim.CapFull);
        task.Status = FactoryTaskStatus.Running;
        task.ClaimId = claimId;
        return Task.FromResult(RunSlotClaim.Claimed);
    }

    public Task<bool> ReleaseAsync(Guid taskId, FactoryTaskStatus terminal, CancellationToken ct = default)
    {
        var task = _tasks[taskId];
        var releasable = task.Status == FactoryTaskStatus.Running
            || (terminal == FactoryTaskStatus.Cancelled && task.Status is FactoryTaskStatus.Queued or FactoryTaskStatus.Hold);
        if (releasable)
            End(task, terminal);
        return Task.FromResult(releasable);
    }

    public Task<bool> FailUnstartedAsync(Guid taskId, string reason, CancellationToken ct = default)
    {
        var task = _tasks[taskId];
        if (task.Status != FactoryTaskStatus.Running) return Task.FromResult(false);
        End(task, FactoryTaskStatus.Failed);
        task.FailureReason = reason;
        return Task.FromResult(true);
    }

    public RerunStart? RequeuedFrom { get; private set; }

    public Task<int> RequeueAsync(Guid taskId, RerunStart? startFrom = null, CancellationToken ct = default)
    {
        var task = _tasks[taskId];
        var requeueable = task.Status is FactoryTaskStatus.Running or FactoryTaskStatus.Failed or FactoryTaskStatus.Cancelled
            && task.TriggerFiringId is null;
        if (requeueable)
        {
            task.Status = FactoryTaskStatus.Queued;
            task.ClaimId = null;
            RequeuedFrom = startFrom;
        }
        return Task.FromResult(requeueable ? 1 : 0);
    }

    public Task<int> CancelByStatusAsync(FactoryTaskStatus status, CancellationToken ct = default)
    {
        var matching = _tasks.Values.Where(t => t.Status == status).ToList();
        matching.ForEach(t => End(t, FactoryTaskStatus.Cancelled));
        return Task.FromResult(matching.Count);
    }

    private static void End(FactoryTask task, FactoryTaskStatus terminal)
    {
        task.Status = terminal;
        task.ClaimId = null;
    }

    private static NotSupportedException Unmodelled(string member) => new($"InMemoryTaskStore does not model {member}");

    public Task<int> RemoveDependencyAsync(Guid taskId, Guid dependsOnId, CancellationToken ct = default) => throw Unmodelled(nameof(RemoveDependencyAsync));
    public Task<Dictionary<Guid, int>> GetUnmetDependencyCountsAsync(IEnumerable<Guid> taskIds, CancellationToken ct = default) => throw Unmodelled(nameof(GetUnmetDependencyCountsAsync));
    public Task<IReadOnlyList<FactoryTask>> GetDependenciesAsync(Guid taskId, CancellationToken ct = default) => throw Unmodelled(nameof(GetDependenciesAsync));
    public Task UpdateJiraKeyAsync(Guid id, string jiraIssueKey, CancellationToken ct = default) => throw Unmodelled(nameof(UpdateJiraKeyAsync));
    public Task<Maybe<FactoryTask>> GetByJiraKeyAsync(string jiraIssueKey, CancellationToken ct = default) => throw Unmodelled(nameof(GetByJiraKeyAsync));
    public Task<bool> BeginSubmittedRunAsync(Guid taskId, FactoryTaskStatus expected, Guid submission, CancellationToken ct = default) => throw Unmodelled(nameof(BeginSubmittedRunAsync));
    public Task<bool> RestoreAfterUnstartedRunAsync(Guid taskId, FactoryTaskStatus prior, Guid submission, CancellationToken ct = default, DateTime? orphanReleasedAt = null) => throw Unmodelled(nameof(RestoreAfterUnstartedRunAsync));
    public Task<RunTaskRelease> ReleaseRunTaskAsync(Guid runId, FactoryTaskStatus terminal, CancellationToken ct = default) => throw Unmodelled(nameof(ReleaseRunTaskAsync));
    public Task<bool> HandOverClaimAsync(Guid taskId, Guid holderRunId, Guid? fromClaim, Guid? toClaim, CancellationToken ct = default) => throw Unmodelled(nameof(HandOverClaimAsync));
    public Task<RewindReentry> TakeOverEndedTaskForRewindAsync(Guid taskId, FactoryTaskStatus observed, Guid rewindClaim, CancellationToken ct = default) => throw Unmodelled(nameof(TakeOverEndedTaskForRewindAsync));
    public Task<IReadOnlyList<Guid>> ReleaseOrphanedRunningTasksAsync(TimeSpan staleAfter, CancellationToken ct = default) => throw Unmodelled(nameof(ReleaseOrphanedRunningTasksAsync));
}

/// The runs of tasks, with the cancel transaction IRunControl promises: a cancelled run ends
/// Cancelled and its task is released Cancelled in the same step, exactly as w2-c's transaction does.
public sealed class InMemoryRunBook(InMemoryTaskStore store) : ITaskRunLookup, IRunControl
{
    private readonly List<Run> _runs = [];

    public List<(Guid RunId, string Reason)> Cancels { get; } = [];
    public IReadOnlyList<FiringStart> FiringsFreedByCancel { get; set; } = [];
    public RunControlFailureKind? RefuseCancelWith { get; set; }

    public Run Open(FactoryTask task, RunStatus status = RunStatus.Running)
    {
        var run = new Run { Id = Guid.NewGuid(), TaskId = task.Id, Status = status };
        _runs.Add(run);
        return run;
    }

    public Run Get(Guid runId) => _runs.Single(r => r.Id == runId);

    public Task<IReadOnlyList<Run>> ListAsync(Guid? taskId = null, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Run>>(_runs.Where(r => taskId is null || r.TaskId == taskId).ToList());

    public async Task<Result<RunCancellation, RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default)
    {
        Cancels.Add((runId, reason));
        if (RefuseCancelWith is { } kind)
            return new RunControlFailure(kind, "refused by test");
        var run = Get(runId);
        run.Status = RunStatus.Cancelled;
        await store.ReleaseAsync(run.TaskId, FactoryTaskStatus.Cancelled, ct);
        return new RunCancellation(run.TaskId, FiringsFreedByCancel);
    }

    public Task StartQueuedRunAsync(NewQueuedRun run, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<UnitResult<RunControlFailure>> ResumeGateAsync(Guid runId, GateVerdict verdict, CancellationToken ct = default) => throw new NotSupportedException();
}

public sealed class RecordingFiringStarts : IFiringStarts
{
    public List<FiringStart> Started { get; } = [];

    public Task StartAsync(IReadOnlyList<FiringStart> starts, CancellationToken ct = default)
    {
        Started.AddRange(starts);
        return Task.CompletedTask;
    }
}

public sealed class RecordingStatusNotifier : ITaskStatusNotifier
{
    public List<(Guid TaskId, string Status)> Notified { get; } = [];

    public Task NotifyTaskStatusChangedAsync(Guid taskId, string newStatus, CancellationToken ct = default)
    {
        Notified.Add((taskId, newStatus));
        return Task.CompletedTask;
    }
}

/// Keeps what was logged so a test can assert a failure was reported, not swallowed.
public sealed class CapturingLogger<T> : ILogger<T>
{
    public List<(LogLevel Level, string Message)> Entries { get; } = [];

    public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
    public bool IsEnabled(LogLevel logLevel) => true;

    public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
        Entries.Add((logLevel, formatter(state, exception)));
}
