using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

internal sealed class InMemoryTriggerRepository : ITriggerRepository
{
    public readonly Dictionary<Guid, Trigger> Rows = [];
    public Exception? Unavailable { get; set; }
    public Task<Maybe<Trigger>> GetAsync(Guid id, CancellationToken ct = default) =>
        Unavailable is not null ? Task.FromException<Maybe<Trigger>>(Unavailable)
            : Task.FromResult(Rows.TryGetValue(id, out var t) ? Maybe.From(t) : Maybe<Trigger>.None);
    public Task<IReadOnlyList<Trigger>> ListForProjectAsync(Guid projectId, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Trigger>>(Rows.Values.Where(t => t.ProjectId == projectId).ToList());
    public Task<IReadOnlyList<Trigger>> ListByEventKindAsync(string eventKind, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Trigger>>(Rows.Values.Where(t => t.Firing.EventKind == eventKind).ToList());
    public Task<bool> TryInsertAsync(Trigger trigger, CancellationToken ct = default)
    {
        if (Rows.Values.Any(t => t.ProjectId == trigger.ProjectId && t.Name == trigger.Name)) return Task.FromResult(false);
        Rows[trigger.Id] = trigger;
        return Task.FromResult(true);
    }
    // Same as TriggerRepository: writes only while the stored configuration equals expected's;
    // an UPDATE matching no row writes nothing and reports false.
    public Task<bool> UpdateAsync(Trigger expected, Trigger updated, CancellationToken ct = default)
    {
        if (!Rows.TryGetValue(updated.Id, out var stored) || Configuration(stored) != Configuration(expected))
            return Task.FromResult(false);
        Rows[updated.Id] = updated with { State = stored.State };
        return Task.FromResult(true);
    }
    private static string Configuration(Trigger t) =>
        System.Text.Json.JsonSerializer.Serialize(new { t.LoopRef, t.Repo, t.Bindings, t.Firing, t.Approval, t.Concurrency });
    public Task SetStateAsync(Guid id, TriggerState state, CancellationToken ct = default)
    {
        if (Rows.TryGetValue(id, out var t)) Rows[id] = t with { State = state };
        return Task.CompletedTask;
    }
    public Task DeleteAsync(Guid id, CancellationToken ct = default) { Rows.Remove(id); return Task.CompletedTask; }
}

internal sealed class InMemoryFiringRepository : ITriggerFiringRepository
{
    public readonly Dictionary<Guid, TriggerFiring> Rows = [];
    public Guid? ThrowOnInsertFor { get; set; }
    public Task<FiringInsert> TryInsertAsync(NewFiring f, CancellationToken ct = default)
    {
        if (f.TriggerId == ThrowOnInsertFor) throw new InvalidOperationException("db down for one trigger");
        if (Rows.Values.Any(r => r.TriggerId == f.TriggerId && r.DedupeKey == f.DedupeKey)) return Task.FromResult(FiringInsert.Duplicate);
        Rows[f.Id] = new TriggerFiring(f.Id, f.TriggerId, DateTime.UtcNow, f.Source, f.DedupeKey, f.EventPayload, f.Outcome, f.OutcomeDetail, null, null, null);
        return Task.FromResult(FiringInsert.Inserted);
    }
    public Exception? Unavailable { get; set; }
    public Task RecordOutcomeAsync(FiringOutcomeRecord r, CancellationToken ct = default)
    {
        ct.ThrowIfCancellationRequested();
        if (Unavailable is not null) throw Unavailable;
        var row = Rows[r.FiringId];
        Rows[r.FiringId] = row with { Outcome = r.Outcome, OutcomeDetail = r.Detail ?? row.OutcomeDetail,
            SupersededBy = r.SupersededBy ?? row.SupersededBy, RunId = r.RunId ?? row.RunId, DecidedAt = DateTime.UtcNow };
        return Task.CompletedTask;
    }
    public Task<Maybe<TriggerFiring>> GetAsync(Guid id, CancellationToken ct = default) =>
        Task.FromResult(Rows.TryGetValue(id, out var f) ? Maybe.From(f) : Maybe<TriggerFiring>.None);
    public Task<IReadOnlyList<TriggerFiring>> ListForTriggerAsync(Guid triggerId, int limit, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<TriggerFiring>>(Rows.Values.Where(r => r.TriggerId == triggerId).OrderByDescending(r => r.ReceivedAt).Take(limit).ToList());
    public bool UnfinishedWork { get; set; }
    public Task<bool> HasUnfinishedWorkAsync(Guid triggerId, CancellationToken ct = default) => Task.FromResult(UnfinishedWork);
}

internal sealed class StubLoopRegistry(params LoopVersionInfo[] versions) : ILoopRegistryClient
{
    public bool Unreachable { get; set; }
    public Exception? Throws { get; set; }
    private int _calls;
    public int Calls => _calls;
    public Task<Maybe<LoopVersionInfo>> GetVersionAsync(string name, int? version, CancellationToken ct)
    {
        Interlocked.Increment(ref _calls);
        if (Throws is not null) throw Throws;
        if (Unreachable) throw new HttpRequestException("context-service unreachable");
        var match = versions.Where(v => v.Name == name && (version is null || v.Version == version)).OrderByDescending(v => v.Version).FirstOrDefault();
        return Task.FromResult(match is null ? Maybe<LoopVersionInfo>.None : Maybe.From(match));
    }
}

internal sealed class InMemoryProjects : IProjectRepository
{
    public Project Project { get; } = new()
    {
        Id = Guid.NewGuid(),
        Name = "my-app",
        Repos = [new ProjectRepo { Repo = "me/app", RepoUrl = "https://github.com/me/app.git" }],
    };

    public Task<Maybe<Project>> GetByIdAsync(Guid id, CancellationToken ct = default) =>
        Task.FromResult(id == Project.Id ? Maybe.From(Project) : Maybe<Project>.None);
    public Task<Maybe<Project>> GetByNameAsync(string name, CancellationToken ct = default) =>
        Task.FromResult(name == Project.Name ? Maybe.From(Project) : Maybe<Project>.None);
    public Task<IReadOnlyList<Project>> ListAsync(ProjectStatus? status = null, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<Project> CreateAsync(Project project, CancellationToken ct = default) => throw new NotSupportedException();
    public Task UpdateAsync(Project project, CancellationToken ct = default) => throw new NotSupportedException();
    public Task UpdateConfigAsync(
        Guid projectId, string? defaultLoopRef, IReadOnlyDictionary<string, object?> slotOverrides,
        JiraIntakeFilter intakeFilter, string? jiraProjectKey, string? defaultEngine, CancellationToken ct = default)
    {
        if (projectId == Project.Id)
        {
            Project.DefaultLoopRef = defaultLoopRef;
            Project.SlotOverrides = new Dictionary<string, object?>(slotOverrides);
            Project.IntakeFilter = intakeFilter;
            Project.JiraProjectKey = jiraProjectKey;
            Project.DefaultEngine = defaultEngine;
        }
        return Task.CompletedTask;
    }
    public Task CompleteIntakeAsync(Guid projectId, string requirementsJson, CancellationToken ct = default) => throw new NotSupportedException();
    public Task SetPhaseAsync(Guid projectId, string phase, CancellationToken ct = default) => throw new NotSupportedException();
    public Task AddRepoAsync(ProjectRepo repo, CancellationToken ct = default) => throw new NotSupportedException();
    public Task RemoveRepoAsync(Guid projectId, string repo, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<IReadOnlyList<Project>> FindActiveByRepoAsync(string repo, CancellationToken ct = default) => throw new NotSupportedException();
    public Task DeleteAsync(Guid projectId, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<ProjectGoal> AddGoalAsync(ProjectGoal goal, CancellationToken ct = default) => throw new NotSupportedException();
    public Task UpdateGoalAsync(ProjectGoal goal, CancellationToken ct = default) => throw new NotSupportedException();
}

internal sealed class InMemoryTriggerRuntime(
    InMemoryTriggerRepository triggers, InMemoryFiringRepository firings) : ITriggerRuntime
{
    public readonly Dictionary<Guid, TriggerRuntime> Runtimes = [];
    public readonly Dictionary<Guid, DateTime> UpdatedAt = [];
    public Exception? Throws { get; set; }
    public List<CancellationToken> Tokens { get; } = [];
    public List<(Guid TriggerId, FiringInput Input)> Applied { get; } = [];

    public TriggerRuntime RuntimeOf(Guid triggerId) =>
        Runtimes.TryGetValue(triggerId, out var r) ? r : TriggerRuntime.Idle;

    public async Task<Maybe<FiringDecision>> ApplyAsync(Guid triggerId, FiringInput input, CancellationToken ct = default)
    {
        Tokens.Add(ct);
        if (Throws is not null) throw Throws;
        var trigger = await triggers.GetAsync(triggerId, CancellationToken.None);
        if (trigger.HasNoValue) return Maybe<FiringDecision>.None;
        Applied.Add((triggerId, input));
        var decision = FiringDecider.Decide(RuntimeOf(triggerId), input, trigger.Value.Policy);
        Runtimes[triggerId] = decision.Runtime;
        UpdatedAt[triggerId] = DateTime.UtcNow;
        foreach (var record in decision.Actions.OfType<FiringAction.Record>())
            await firings.RecordOutcomeAsync(new FiringOutcomeRecord(record.FiringId, record.Outcome, record.Detail, record.SupersededBy, null));
        return decision;
    }

    public async Task<bool> RecordRunStartedAsync(Guid triggerId, Guid firingId, Guid runId, CancellationToken ct = default)
    {
        await firings.RecordOutcomeAsync(new FiringOutcomeRecord(firingId, FiringOutcome.Started, null, null, runId), ct);
        var runtime = RuntimeOf(triggerId);
        if (!runtime.InFlight.Any(r => r.FiringId == firingId)) return false;
        Runtimes[triggerId] = runtime.WithRunId(firingId, runId);
        UpdatedAt[triggerId] = DateTime.UtcNow;
        return true;
    }

    public Task<IReadOnlyList<FactoryOrchestrator.Core.Execution.FiringStart>> ListUnstartedAsync(TimeSpan olderThan, CancellationToken ct = default)
    {
        var cutoff = DateTime.UtcNow - olderThan;
        IReadOnlyList<FactoryOrchestrator.Core.Execution.FiringStart> unstarted = Runtimes
            .Where(kv => UpdatedAt.GetValueOrDefault(kv.Key) < cutoff)
            .SelectMany(kv => kv.Value.InFlight.Where(r => r.RunId is null).Select(r => new FactoryOrchestrator.Core.Execution.FiringStart(kv.Key, r.FiringId)))
            .ToList();
        return Task.FromResult(unstarted);
    }
}

internal sealed class StubRunSubmitter : ITriggeredRunSubmitter
{
    public readonly Dictionary<Guid, TriggeredRunSubmission> Outcomes = [];
    public readonly HashSet<Guid> ThrowFor = [];
    public readonly List<(Guid TriggerId, Guid FiringId)> Submitted = [];

    public Task<TriggeredRunSubmission> SubmitAsync(Guid triggerId, Guid firingId, CancellationToken ct)
    {
        Submitted.Add((triggerId, firingId));
        if (ThrowFor.Contains(firingId)) throw new HttpRequestException("pin resolution failed");
        var outcome = Outcomes.TryGetValue(firingId, out var custom)
            ? custom
            : TriggeredRunSubmission.Started(Guid.NewGuid());
        return Task.FromResult(outcome);
    }

    public Task<Guid?> FindRunAsync(Guid firingId, CancellationToken ct) =>
        Task.FromResult<Guid?>(null);
}

internal sealed class InMemoryReceipts : IWebhookReceiptRepository
{
    public readonly Dictionary<(string SourceKey, string EventKind), DateTime> Rows = [];
    public Task RecordAsync(string sourceKey, string eventKind, CancellationToken ct = default)
    {
        Rows[(sourceKey, eventKind)] = DateTime.UtcNow;
        return Task.CompletedTask;
    }
    public Task<DateTime?> LastReceivedAsync(string sourceKey, string eventKind, CancellationToken ct = default) =>
        Task.FromResult(Rows.TryGetValue((sourceKey, eventKind), out var at) ? (DateTime?)at : null);
}
