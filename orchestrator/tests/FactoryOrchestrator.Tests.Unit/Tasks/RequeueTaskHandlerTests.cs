using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class RequeueTaskHandlerTests
{
    private readonly InMemoryTaskStore _store = new();
    private readonly InMemoryRunBook _runs;
    private readonly RequeueTaskHandler _sut;

    public RequeueTaskHandlerTests()
    {
        _runs = new InMemoryRunBook(_store);
        var cascade = new TaskCancelCascade(_runs, _runs, new RecordingFiringStarts(), _store,
            new RecordingStatusNotifier(), new CapturingLogger<TaskCancelCascade>());
        _sut = new RequeueTaskHandler(_store, _store, cascade);
    }

    private async Task<TaskRequeueOutcome> Requeue(FactoryTask task) => await _sut.Handle(new RequeueTaskCommand(task.Id), default);

    [Fact]
    public async Task CancelsTheOpenRunOfARunningTask_BeforeRequeueingIt()
    {
        var task = _store.Seed(FactoryTaskStatus.Running, claimId: Guid.NewGuid());
        var run = _runs.Open(task);

        var outcome = await Requeue(task);

        Assert.Equal(TaskRequeueOutcome.Requeued, outcome);
        Assert.Equal(RunStatus.Cancelled, _runs.Get(run.Id).Status);
        Assert.Equal(FactoryTaskStatus.Queued, task.Status);
        Assert.Null(task.ClaimId);
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Failed)]
    [InlineData(FactoryTaskStatus.Cancelled)]
    public async Task RequeuesAnEndedTaskWithoutCancellingAnything(FactoryTaskStatus status)
    {
        var task = _store.Seed(status);

        var outcome = await Requeue(task);

        Assert.Equal(TaskRequeueOutcome.Requeued, outcome);
        Assert.Empty(_runs.Cancels);
    }

    [Theory]
    [InlineData(RerunStart.Main)]
    [InlineData(RerunStart.SavedWork)]
    public async Task RecordsWhereTheRerunStarts(RerunStart start)
    {
        var task = _store.Seed(FactoryTaskStatus.Failed);

        await _sut.Handle(new RequeueTaskCommand(task.Id, start), default);

        Assert.Equal(start, _store.RequeuedFrom);
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Completed)]
    [InlineData(FactoryTaskStatus.Queued)]
    [InlineData(FactoryTaskStatus.Hold)]
    public async Task RefusesATaskOutsideTheRerunnableSet(FactoryTaskStatus status)
    {
        var task = _store.Seed(status);

        Assert.Equal(TaskRequeueOutcome.NotRerunnable, await Requeue(task));
        Assert.Equal(status, task.Status);
    }

    // A refused requeue must not cost the operator a live run.
    [Fact]
    public async Task RefusesATriggerFiringsTask_AndLeavesItsRunRunning()
    {
        var task = _store.Seed(FactoryTaskStatus.Running, triggerFiringId: Guid.NewGuid());
        var run = _runs.Open(task);

        var outcome = await Requeue(task);

        Assert.Equal(TaskRequeueOutcome.OwnedByTriggerFiring, outcome);
        Assert.Equal(RunStatus.Running, _runs.Get(run.Id).Status);
        Assert.Equal(FactoryTaskStatus.Running, task.Status);
    }

    [Fact]
    public async Task RefusesAMissingTask()
    {
        var outcome = await _sut.Handle(new RequeueTaskCommand(Guid.NewGuid()), default);

        Assert.Equal(TaskRequeueOutcome.NotRerunnable, outcome);
    }
}
