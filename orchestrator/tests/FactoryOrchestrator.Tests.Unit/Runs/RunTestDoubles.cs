using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Runs;

/// A run store that behaves like the table: what a test reads back is what the handler wrote.
internal sealed class InMemoryRuns : IRunRepository, ITaskRunLookup
{
    public Dictionary<Guid, Run> Runs { get; } = [];
    public Dictionary<Guid, FactoryTask> Tasks { get; } = [];
    public Dictionary<Guid, List<RunStep>> Steps { get; } = [];
    public Dictionary<Guid, List<RunCycle>> Cycles { get; } = [];
    public RunTreeNode? Tree { get; set; }

    public Run Add(Run run)
    {
        Runs[run.Id] = run;
        return run;
    }

    public Run AddRun(RunStatus status, Guid? taskId = null, Guid? pinId = null, string? prUrl = null) =>
        Add(new Run
        {
            Id = Guid.NewGuid(),
            TaskId = taskId ?? Guid.NewGuid(),
            Status = status,
            PinId = pinId,
            PinContentHash = pinId is null ? null : "hash-" + pinId,
            PrUrl = prUrl,
            StartedAt = DateTime.UtcNow,
        });

    public Task<Maybe<Run>> GetByIdAsync(Guid id, CancellationToken ct = default) =>
        Task.FromResult(Runs.TryGetValue(id, out var run) ? Maybe.From(run) : Maybe<Run>.None);

    public Task<IReadOnlyList<Run>> ListAsync(Guid? taskId = null, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Run>>(Runs.Values.Where(r => taskId is null || r.TaskId == taskId)
            .OrderByDescending(r => r.StartedAt).ToList());

    public Task<(IReadOnlyList<Run> Items, int Total)> ListPagedAsync(
        Guid? taskId = null,
        RunStatus? status = null,
        int limit = 25,
        int offset = 0,
        Guid? projectId = null,
        string? loopRef = null,
        string? search = null,
        CancellationToken ct = default)
    {
        var matching = Runs.Values
            .Where(r => MatchesFilters(r, taskId, status, projectId, loopRef, search))
            .OrderByDescending(r => r.StartedAt).ToList();
        return Task.FromResult<(IReadOnlyList<Run>, int)>((matching.Skip(offset).Take(limit).ToList(), matching.Count));
    }

    private bool MatchesFilters(
        Run r, Guid? taskId, RunStatus? status, Guid? projectId, string? loopRef, string? search)
    {
        Tasks.TryGetValue(r.TaskId, out var task);
        task ??= r.Task;
        if (taskId.HasValue && r.TaskId != taskId.Value) return false;
        if (status.HasValue && r.Status != status.Value) return false;
        if (projectId.HasValue && task?.ProjectId != projectId.Value) return false;
        if (!string.IsNullOrWhiteSpace(loopRef) && !MatchesLoopRef(task?.LoopRef, loopRef.Trim())) return false;
        return string.IsNullOrWhiteSpace(search) || MatchesSearch(r, task, search.Trim());
    }

    private static bool MatchesLoopRef(string? actual, string expected) =>
        actual is not null && (actual == expected || actual.StartsWith($"{expected}@", StringComparison.Ordinal));

    private static bool MatchesSearch(Run r, FactoryTask? t, string needle) =>
        ContainsIgnoreCase(r.Id.ToString(), needle)
        || ContainsIgnoreCase(t?.SourceBranch, needle)
        || ContainsIgnoreCase(t?.LoopRef, needle)
        || ContainsIgnoreCase(t?.Repo, needle)
        || ContainsIgnoreCase(r.PrUrl, needle)
        || ContainsIgnoreCase(r.Error, needle)
        || ContainsIgnoreCase(r.TerminationReason, needle)
        || ContainsIgnoreCase(r.FailureReason, needle)
        || ContainsIgnoreCase(t?.Title, needle)
        || ContainsIgnoreCase(t?.Description, needle);

    private static bool ContainsIgnoreCase(string? haystack, string needle) =>
        haystack?.Contains(needle, StringComparison.OrdinalIgnoreCase) == true;

    public Task<IReadOnlyList<Run>> ListByStatusAsync(RunStatus status, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Run>>(Runs.Values.Where(r => r.Status == status).OrderBy(r => r.StartedAt).ToList());

    public Task<RunStep> AddStepAsync(RunStep step, CancellationToken ct = default)
    {
        step.Id = Guid.NewGuid();
        step.StartedAt = DateTime.UtcNow;
        StepsOf(step.RunId).Add(step);
        return Task.FromResult(step);
    }

    public Task UpdateStepAsync(RunStep step, CancellationToken ct = default) => Task.CompletedTask;

    public Task<Maybe<RunStep>> GetStepAsync(Guid stepId, CancellationToken ct = default) =>
        Task.FromResult(Steps.Values.SelectMany(s => s).FirstOrDefault(s => s.Id == stepId) is { } found
            ? Maybe.From(found) : Maybe<RunStep>.None);

    public Task<IReadOnlyList<RunStep>> ListStepsAsync(Guid runId, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<RunStep>>(StepsOf(runId).ToList());

    public Task<bool> SetPrUrlAsync(Guid runId, string? prUrl, CancellationToken ct = default)
    {
        if (!Runs.TryGetValue(runId, out var run)) return Task.FromResult(false);
        run.PrUrl = prUrl;
        return Task.FromResult(true);
    }

    public Task<Maybe<Run>> FindByPrUrlAsync(string prUrl, CancellationToken ct = default) =>
        Task.FromResult(Runs.Values.FirstOrDefault(r => r.PrUrl == prUrl) is { } found ? Maybe.From(found) : Maybe<Run>.None);

    public Task<IReadOnlyList<Run>> ListChildrenAsync(Guid parentRunId, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Run>>(Runs.Values.Where(r => r.ParentRunId == parentRunId).ToList());

    public Task<RunTreeNode?> GetTreeAsync(Guid runId, CancellationToken ct = default) => Task.FromResult(Tree);

    public Task<IReadOnlyList<RunCycle>> GetCyclesAsync(Guid runId, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<RunCycle>>(Cycles.TryGetValue(runId, out var list) ? list : []);

    private List<RunStep> StepsOf(Guid runId) =>
        Steps.TryGetValue(runId, out var list) ? list : Steps[runId] = [];
}

/// The operator-facing transactions, with the state machine the real ones enforce: a gate answer
/// needs a waiting run, a cancel needs an open one, and a refusal changes nothing.
internal sealed class InMemoryRunControl(InMemoryRuns store) : IRunControl
{
    public Dictionary<Guid, GateVerdict> Verdicts { get; } = [];
    public Dictionary<Guid, string> CancelReasons { get; } = [];
    public IReadOnlyList<FiringStart> PendingStartsOnCancel { get; set; } = [];
    public Exception? StartFailure { get; set; }
    public bool StartFailureAfterCommit { get; set; }

    public Task StartQueuedRunAsync(NewQueuedRun run, CancellationToken ct = default)
    {
        if (StartFailure is not null && !StartFailureAfterCommit)
            throw StartFailure;
        store.Add(new Run
        {
            Id = run.RunId, TaskId = run.TaskId, ClaimId = run.ClaimId, Status = RunStatus.Queued,
            PinId = run.PinId, PinContentHash = run.PinContentHash, RewoundFromRunId = run.RewoundFromRunId,
            RewindToSha = run.RewindToSha, StartNode = run.StartNode, ParentRunId = run.ParentRunId,
            StartedAt = DateTime.UtcNow,
        });
        return StartFailure is not null ? Task.FromException(StartFailure) : Task.CompletedTask;
    }

    public Task<UnitResult<RunControlFailure>> ResumeGateAsync(Guid runId, GateVerdict verdict, CancellationToken ct = default)
    {
        if (!store.Runs.TryGetValue(runId, out var run))
            return Task.FromResult(UnitResult.Failure(new RunControlFailure(RunControlFailureKind.RunNotFound, "no such run")));
        if (RunStatusWire.IsTerminal(run.Status))
            return Task.FromResult(UnitResult.Failure(new RunControlFailure(RunControlFailureKind.AlreadyEnded, "ended")));
        if (run.Status != RunStatus.WaitingGate)
            return Task.FromResult(UnitResult.Failure(new RunControlFailure(RunControlFailureKind.NotWaitingForGate, "not at a gate")));
        run.Status = RunStatus.Queued;
        Verdicts[runId] = verdict;
        return Task.FromResult(UnitResult.Success<RunControlFailure>());
    }

    public Task<Result<RunCancellation, RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default)
    {
        if (!store.Runs.TryGetValue(runId, out var run))
            return Task.FromResult(Result.Failure<RunCancellation, RunControlFailure>(new(RunControlFailureKind.RunNotFound, "no such run")));
        if (RunStatusWire.IsTerminal(run.Status))
            return Task.FromResult(Result.Failure<RunCancellation, RunControlFailure>(new(RunControlFailureKind.AlreadyEnded, "ended")));
        run.Status = RunStatus.Cancelled;
        run.CompletedAt = DateTime.UtcNow;
        CancelReasons[runId] = reason;
        return Task.FromResult(Result.Success<RunCancellation, RunControlFailure>(new(run.TaskId, PendingStartsOnCancel)));
    }
}

internal sealed class RecordingFiringStarts : IFiringStarts
{
    public List<FiringStart> Started { get; } = [];
    public Exception? Failure { get; set; }

    public Task StartAsync(IReadOnlyList<FiringStart> starts, CancellationToken ct)
    {
        if (Failure is not null) throw Failure;
        Started.AddRange(starts);
        return Task.CompletedTask;
    }
}

internal sealed class InMemoryAttention : IAttentionRepository
{
    public List<AttentionItem> Items { get; } = [];

    public Task<AttentionItem> CreateAsync(AttentionItem item, CancellationToken ct = default)
    {
        Items.Add(item);
        return Task.FromResult(item);
    }

    public Task<IReadOnlyList<AttentionItem>> ListAsync(
        bool? resolved = null, string? eventType = null, Guid? taskId = null, int limit = 50, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<AttentionItem>>(Items.Where(i =>
            (resolved is null || i.Resolved == resolved) && (eventType is null || i.EventType == eventType)
            && (taskId is null || i.TaskId == taskId)).Take(limit).ToList());

    public Task ResolveAsync(Guid id, string? resolvedBy = null, CancellationToken ct = default) =>
        Replace(i => i.Id == id, resolvedBy);

    public Task ResolveByRunAndTypeAsync(Guid runId, string eventType, string? resolvedBy = null, CancellationToken ct = default) =>
        Replace(i => i.RunId == runId && i.EventType == eventType && !i.Resolved, resolvedBy);

    public Task<int> UnresolvedCountAsync(CancellationToken ct = default) =>
        Task.FromResult(Items.Count(i => !i.Resolved));

    private Task Replace(Func<AttentionItem, bool> match, string? by)
    {
        for (var i = 0; i < Items.Count; i++)
            if (match(Items[i]))
                Items[i] = Items[i] with { Resolved = true, ResolvedBy = by, ResolvedAt = DateTime.UtcNow };
        return Task.CompletedTask;
    }
}

/// The task side of a submission, recording what the handler asked of it so a test can assert
/// the task was committed before the run and released when the run did not start.
internal sealed class InMemorySubmittedTasks : ISubmittedRunTasks
{
    public FactoryTask? ReuseResult { get; set; }
    public SubmitRunError? CommitFailure { get; set; }
    public List<CommittedTask> Committed { get; } = [];
    public List<SubmitRunRequest> CommittedRequests { get; } = [];
    public List<(CommittedTask Task, string Cause)> Released { get; } = [];

    public Task<Result<FactoryTask?, SubmitRunError>> FindToReuseAsync(SubmitRunRequest req, Guid projectId, CancellationToken ct) =>
        Task.FromResult(Result.Success<FactoryTask?, SubmitRunError>(ReuseResult));

    public Task<Result<CommittedTask, SubmitRunError>> CommitAsync(
        SubmitRunRequest req, Guid projectId, FactoryTask? reusedTask, SubmissionIdentity? identity, CancellationToken ct)
    {
        if (CommitFailure is { } failure)
            return Task.FromResult(Result.Failure<CommittedTask, SubmitRunError>(failure));
        var task = reusedTask ?? new FactoryTask { Id = identity?.TaskId ?? Guid.NewGuid(), Status = FactoryTaskStatus.Running, LoopRef = req.Loop };
        var committed = new CommittedTask(task, reusedTask?.Status, Guid.NewGuid());
        Committed.Add(committed);
        CommittedRequests.Add(req);
        return Task.FromResult(Result.Success<CommittedTask, SubmitRunError>(committed));
    }

    public Task ReleaseUnstartedAsync(CommittedTask committed, string cause)
    {
        Released.Add((committed, cause));
        return Task.CompletedTask;
    }
}

/// A pin cut that resolves every loop ref it was taught and refuses the rest, as the real one
/// does for a loop it cannot find.
internal sealed class KnownLoopsPinResolver : IPinResolver
{
    public Dictionary<string, PinResolution> Known { get; } = [];
    public List<(string Loop, string Namespace, IReadOnlyDictionary<string, object?> Params)> Cuts { get; } = [];

    private Exception? _failure;
    public void Throw(Exception failure) => _failure = failure;

    public PinResolution Teach(string loop)
    {
        var pin = new PinResolution(Guid.NewGuid(), "hash-" + loop);
        Known[loop] = pin;
        return pin;
    }

    public Task<PinResolution> ResolveAsync(
        string loopRef, string @namespace, IReadOnlyDictionary<string, object?> parameters, CancellationToken ct = default)
    {
        Cuts.Add((loopRef, @namespace, parameters));
        if (_failure is not null) throw _failure;
        return Known.TryGetValue(loopRef, out var pin)
            ? Task.FromResult(pin)
            : throw new KeyNotFoundException($"no loop {loopRef}");
    }
}

/// A placement resolver that answers one fixed placement (or refusal) and records what it was asked,
/// for tests whose subject is not the precedence itself.
internal sealed class FixedPlacementResolver : IRunPlacementResolver
{
    public RunPlacement Placement { get; set; } = new("docker", "pi", PlacementSource.PlatformDefault);
    public SubmitRunFailure? Refusal { get; set; }
    public List<PlacementRequest> Asked { get; } = [];

    public Task<Result<RunPlacement, SubmitRunFailure>> ResolveAsync(PlacementRequest request, CancellationToken ct)
    {
        Asked.Add(request);
        return Task.FromResult(Refusal is { } refusal
            ? Result.Failure<RunPlacement, SubmitRunFailure>(refusal)
            : Result.Success<RunPlacement, SubmitRunFailure>(Placement));
    }
}
