using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class CancelTaskHandlerTests
{
    private readonly InMemoryTaskStore _store = new();
    private readonly InMemoryRunBook _runs;
    private readonly RecordingFiringStarts _firingStarts = new();
    private readonly RecordingStatusNotifier _notifier = new();
    private readonly CapturingLogger<TaskCancelCascade> _log = new();
    private readonly CancelTaskHandler _sut;

    public CancelTaskHandlerTests()
    {
        _runs = new InMemoryRunBook(_store);
        var cascade = new TaskCancelCascade(_runs, _runs, _firingStarts, _store, _notifier, _log);
        _sut = new CancelTaskHandler(_store, cascade);
    }

    [Fact]
    public async Task CancelsAQueuedTaskThatNeverStartedARun()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);

        var result = await _sut.Handle(new CancelTaskCommand(task.Id), default);

        Assert.True(result.IsSuccess);
        Assert.Empty(result.Value.CancelledRunIds);
        Assert.Equal(FactoryTaskStatus.Cancelled, task.Status);
        Assert.Equal([(task.Id, "Cancelled")], _notifier.Notified);
    }

    [Fact]
    public async Task CancelsTheOpenRunOfARunningTask_AndTheTaskEndsCancelled()
    {
        var task = _store.Seed(FactoryTaskStatus.Running, claimId: Guid.NewGuid());
        var run = _runs.Open(task);

        var result = await _sut.Handle(new CancelTaskCommand(task.Id), default);

        Assert.Equal([run.Id], result.Value.CancelledRunIds);
        Assert.Equal(RunStatus.Cancelled, _runs.Get(run.Id).Status);
        Assert.Equal(FactoryTaskStatus.Cancelled, task.Status);
    }

    [Fact]
    public async Task CancelsEveryOpenRun_ButLeavesEndedRunsAlone()
    {
        var task = _store.Seed(FactoryTaskStatus.Running);
        var ended = _runs.Open(task, RunStatus.Completed);
        var waiting = _runs.Open(task, RunStatus.WaitingGate);
        var queued = _runs.Open(task, RunStatus.Queued);

        await _sut.Handle(new CancelTaskCommand(task.Id), default);

        Assert.Equal(RunStatus.Completed, _runs.Get(ended.Id).Status);
        Assert.Equal([waiting.Id, queued.Id], _runs.Cancels.Select(c => c.RunId));
    }

    [Fact]
    public async Task HandsTheTriggerFiringsACancelledRunFreedToTheirStarter()
    {
        var task = _store.Seed(FactoryTaskStatus.Running);
        _runs.Open(task);
        var freed = new FiringStart(Guid.NewGuid(), Guid.NewGuid());
        _runs.FiringsFreedByCancel = [freed];

        await _sut.Handle(new CancelTaskCommand(task.Id), default);

        Assert.Equal([freed], _firingStarts.Started);
    }

    [Fact]
    public async Task StillEndsTheTaskCancelled_AndLogsWhy_WhenItsRunRefusesTheCancel()
    {
        var task = _store.Seed(FactoryTaskStatus.Running);
        _runs.Open(task);
        _runs.RefuseCancelWith = RunControlFailureKind.AlreadyEnded;

        var result = await _sut.Handle(new CancelTaskCommand(task.Id), default);

        Assert.True(result.IsSuccess);
        Assert.Empty(result.Value.CancelledRunIds);
        Assert.Equal(FactoryTaskStatus.Cancelled, task.Status);
        Assert.Contains(_log.Entries, e => e.Level == LogLevel.Warning && e.Message.Contains("AlreadyEnded"));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Completed)]
    [InlineData(FactoryTaskStatus.Failed)]
    [InlineData(FactoryTaskStatus.Cancelled)]
    public async Task RefusesATaskThatAlreadyEnded_AndTouchesNoRun(FactoryTaskStatus ended)
    {
        var task = _store.Seed(ended);
        _runs.Open(task, RunStatus.Running);

        var result = await _sut.Handle(new CancelTaskCommand(task.Id), default);

        Assert.Equal(CancelTaskFailureKind.AlreadyEnded, result.Error.Kind);
        Assert.Empty(_runs.Cancels);
    }

    [Fact]
    public async Task ReportsAMissingTask()
    {
        var result = await _sut.Handle(new CancelTaskCommand(Guid.NewGuid()), default);

        Assert.Equal(CancelTaskFailureKind.NotFound, result.Error.Kind);
    }
}
