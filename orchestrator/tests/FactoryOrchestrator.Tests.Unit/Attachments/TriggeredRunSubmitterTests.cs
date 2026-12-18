using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class TriggeredRunSubmitterTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryProjects _projects = new();
    private readonly Dictionary<Guid, FactoryTask> _tasks = [];
    private readonly Runs.InMemoryRuns _runs = new();
    private readonly InMemoryRunControl _runControl;
    private readonly KnownLoopsPinResolver _pins = new();
    private int _ineligibleReleases;

    public TriggeredRunSubmitterTests()
    {
        _runControl = new InMemoryRunControl(_runs);
        _pins.Teach("sf-acceptance@4");
    }

    private TriggeredRunSubmitter BuildSubmitter(IPinResolver? pinResolver = null)
    {
        var taskRepo = MethodStub.Of<ITaskRepository>(
            ("GetByIdAsync", (Guid id, CancellationToken ct) => _tasks.TryGetValue(id, out var t) ? Maybe.From(t) : Maybe<FactoryTask>.None));
        var taskClaim = MethodStub.Of<ITaskClaim>(
            ("TryCreateAsync", (FactoryTask t, CancellationToken ct) => _tasks.TryAdd(t.Id, t)));
        var queue = MethodStub.Of<ITaskQueue>(
            ("BeginSubmittedRunAsync", (Guid id, FactoryTaskStatus expected, Guid sub, CancellationToken ct) =>
            {
                if (!_tasks.TryGetValue(id, out var t) || t.Status != expected) return false;
                if (t.Status == FactoryTaskStatus.Running && t.ClaimId != sub) return false;
                t.Status = FactoryTaskStatus.Running;
                t.ClaimId = sub;
                return true;
            }),
            ("ReleaseAsync", (Guid id, FactoryTaskStatus terminal, CancellationToken ct) =>
            {
                if (!_tasks.TryGetValue(id, out var t) || t.Status != FactoryTaskStatus.Running)
                {
                    _ineligibleReleases++;
                    return false;
                }
                t.Status = terminal;
                t.ClaimId = null;
                return true;
            }),
            ("RestoreAfterUnstartedRunAsync", (Guid id, FactoryTaskStatus prior, Guid sub, CancellationToken ct, DateTime? mark) =>
            {
                if (!_tasks.TryGetValue(id, out var t) || t.Status != FactoryTaskStatus.Running || t.ClaimId != sub)
                {
                    _ineligibleReleases++;
                    return false;
                }
                t.Status = prior;
                t.ClaimId = null;
                return true;
            }));
        var runTasks = new SubmittedRunTasks(_projects, taskRepo, taskClaim, queue, NullLogger<SubmittedRunTasks>.Instance);
        var resolver = new SubmissionResolver(pinResolver ?? _pins);
        var submitRun = new SubmitRunHandler(_projects, resolver, new LoopBindingResolver(new StubLoopRegistry(), NullLogger<LoopBindingResolver>.Instance), new FixedPlacementResolver(), runTasks, new CancellingRunControl(_runControl), _runs, NullLogger<SubmitRunHandler>.Instance);
        return new TriggeredRunSubmitter(_triggers, _firings, _projects, _runs, submitRun);
    }

    private (Trigger Trigger, TriggerFiring Firing) SeedOnMergeFiring()
    {
        var trigger = new Trigger(Guid.NewGuid(), _projects.Project.Id, "on-merge", "sf-acceptance@4", "me/app",
            new Dictionary<string, TriggerBinding> { ["sha"] = new TriggerBinding.FromEvent("commit_sha") },
            new FiringSpec.BranchMerge("main"), TriggerState.Active, TriggerApproval.None, TriggerConcurrency.Serialize,
            DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
        var firing = new TriggerFiring(Guid.NewGuid(), trigger.Id, DateTime.UtcNow, "github", "d1",
            new Dictionary<string, string> { ["commit_sha"] = "abc123" }, FiringOutcome.Pending, null, null, null, null);
        _firings.Rows[firing.Id] = firing;
        return (trigger, firing);
    }

    [Fact]
    public async Task TriggeredRun_SubmitsTheTriggersLoopWithResolvedBindings()
    {
        var (trigger, firing) = SeedOnMergeFiring();

        var outcome = await BuildSubmitter().SubmitAsync(trigger.Id, firing.Id, default);

        Assert.NotNull(outcome.RunId);
        var cut = Assert.Single(_pins.Cuts);
        Assert.Equal("sf-acceptance@4", cut.Loop);
        Assert.Equal("abc123", cut.Params["sha"]);
        Assert.Contains("on-merge", _tasks[firing.Id].Description);
    }

    [Fact]
    public async Task IssueFiring_TitlesTheRunByTheIssueAndKeepsEveryEventField()
    {
        var trigger = new Trigger(Guid.NewGuid(), _projects.Project.Id, "factory-label", "sf-acceptance@4", "me/app",
            new Dictionary<string, TriggerBinding>(), new FiringSpec.GitHubIssue("factory"), TriggerState.Active,
            TriggerApproval.None, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
        var firing = new TriggerFiring(Guid.NewGuid(), trigger.Id, DateTime.UtcNow, "event:github_issue", "d2",
            new Dictionary<string, string> { ["issue_title"] = "Show how many todos are left", ["issue_body"] = "Below the list" },
            FiringOutcome.Pending, null, null, null, null);
        _firings.Rows[firing.Id] = firing;

        await BuildSubmitter().SubmitAsync(trigger.Id, firing.Id, default);

        var description = _tasks[firing.Id].Description;
        Assert.Equal("Show how many todos are left", description.Split('\n')[0]);
        Assert.Contains("issue_body=Below the list", description);
        Assert.Contains("factory-label", description);
    }

    [Fact]
    public async Task FiringForADeletedTrigger_FailsWithAReasonInsteadOfThrowing()
    {
        var outcome = await BuildSubmitter().SubmitAsync(Guid.NewGuid(), Guid.NewGuid(), default);

        Assert.Null(outcome.RunId);
        Assert.False(outcome.IsUnconfirmed);
        Assert.Contains("no longer exists", outcome.Error);
    }

    [Fact]
    public async Task SubmittingTheSameFiringTwice_YieldsOneRun()
    {
        var (trigger, firing) = SeedOnMergeFiring();
        var submitter = BuildSubmitter();

        var first = await submitter.SubmitAsync(trigger.Id, firing.Id, default);
        var second = await submitter.SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal(first.RunId, second.RunId);
        Assert.Equal(first.RunId, Assert.Single(_runs.Runs.Values).Id);
    }

    [Fact]
    public async Task SubmittedRun_IsFoundFromItsFiring()
    {
        var (trigger, firing) = SeedOnMergeFiring();
        var submitter = BuildSubmitter();
        Assert.Null(await submitter.FindRunAsync(firing.Id, default));

        var submitted = await submitter.SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal(submitted.RunId, await submitter.FindRunAsync(firing.Id, default));
    }

    [Fact]
    public async Task AttemptThatFailedBeforeCommitting_IsRetriedForTheSameTaskWithOneRun()
    {
        var (trigger, firing) = SeedOnMergeFiring();
        var submitter = BuildSubmitter();
        _runControl.StartFailure = new TimeoutException("postgres transient");

        await Assert.ThrowsAsync<TimeoutException>(() => submitter.SubmitAsync(trigger.Id, firing.Id, default));
        _runControl.StartFailure = null;
        var retried = await submitter.SubmitAsync(trigger.Id, firing.Id, default);

        var run = Assert.Single(_runs.Runs.Values);
        Assert.Equal(run.Id, retried.RunId);
        Assert.Equal(firing.Id, run.TaskId);
        Assert.Equal(FactoryTaskStatus.Running, _tasks[firing.Id].Status);
    }

    [Fact]
    public async Task FailedAttempts_ReleaseTheFiringsTaskOnceEach()
    {
        var (trigger, firing) = SeedOnMergeFiring();
        var submitter = BuildSubmitter();

        foreach (var _ in Enumerable.Range(0, 2))
        {
            _runControl.StartFailure = new TimeoutException("postgres transient");
            await Assert.ThrowsAsync<TimeoutException>(() => submitter.SubmitAsync(trigger.Id, firing.Id, default));
            Assert.Equal(FactoryTaskStatus.Failed, _tasks[firing.Id].Status);
        }
        _runControl.StartFailure = null;
        await submitter.SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal(0, _ineligibleReleases);
        Assert.Equal(FactoryTaskStatus.Running, _tasks[firing.Id].Status);
    }

    [Fact]
    public async Task AttemptWhoseStartCommittedThenThrew_RetryYieldsThatSameRun()
    {
        var (trigger, firing) = SeedOnMergeFiring();
        var submitter = BuildSubmitter();
        _runControl.StartFailure = new TimeoutException("ack lost");
        _runControl.StartFailureAfterCommit = true;

        await Assert.ThrowsAsync<TimeoutException>(() => submitter.SubmitAsync(trigger.Id, firing.Id, default));
        _runControl.StartFailure = null;
        var retried = await submitter.SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal(Assert.Single(_runs.Runs.Values).Id, retried.RunId);
    }

    [Fact]
    public async Task SubmissionWhoseTokenIsCancelled_StartsNoRun()
    {
        var (trigger, firing) = SeedOnMergeFiring();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            BuildSubmitter().SubmitAsync(trigger.Id, firing.Id, new CancellationToken(canceled: true)));

        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public async Task FiringsTask_IsRunningOnceItsRunIsSubmitted()
    {
        var (trigger, firing) = SeedOnMergeFiring();

        await BuildSubmitter().SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal(FactoryTaskStatus.Running, _tasks[firing.Id].Status);
    }

    [Fact]
    public async Task FiringsTask_IsMarkedAsTheFirings()
    {
        var (trigger, firing) = SeedOnMergeFiring();

        await BuildSubmitter().SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal(firing.Id, _tasks[firing.Id].TriggerFiringId);
    }

    private sealed class CancellingRunControl(IRunControl inner) : IRunControl
    {
        public Task StartQueuedRunAsync(FactoryOrchestrator.Core.Execution.NewQueuedRun run, CancellationToken ct = default)
        {
            ct.ThrowIfCancellationRequested();
            return inner.StartQueuedRunAsync(run, ct);
        }
        public Task<UnitResult<FactoryOrchestrator.Core.Execution.RunControlFailure>> ResumeGateAsync(Guid runId, FactoryOrchestrator.Core.Execution.GateVerdict verdict, CancellationToken ct = default) =>
            inner.ResumeGateAsync(runId, verdict, ct);
        public Task<Result<FactoryOrchestrator.Core.Execution.RunCancellation, FactoryOrchestrator.Core.Execution.RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default) =>
            inner.CancelAsync(runId, reason, ct);
    }

    [Fact]
    public async Task RefusedSubmission_LeavesNoTaskForTheFiring()
    {
        var (trigger, firing) = SeedOnMergeFiring();

        var outcome = await BuildSubmitter(new KnownLoopsPinResolver()).SubmitAsync(trigger.Id, firing.Id, default);

        Assert.Equal("submit_run: PinUnresolved: loop sf-acceptance@4 did not resolve to a pin: no loop sf-acceptance@4", outcome.Error);
        Assert.False(_tasks.ContainsKey(firing.Id));
    }

    [Fact]
    public async Task An_unreachable_pin_store_leaves_the_firing_unconfirmed_for_the_sweep_not_failed()
    {
        var (trigger, firing) = SeedOnMergeFiring();
        var pins = new KnownLoopsPinResolver();
        pins.Throw(new PinStoreUnavailableException("connection refused"));

        var outcome = await BuildSubmitter(pins).SubmitAsync(trigger.Id, firing.Id, default);

        Assert.True(outcome.IsUnconfirmed);
        Assert.Contains("connection refused", outcome.Error);
    }
}
