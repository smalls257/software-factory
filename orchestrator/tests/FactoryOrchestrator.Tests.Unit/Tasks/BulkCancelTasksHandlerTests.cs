using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class BulkCancelTasksHandlerTests
{
    private readonly InMemoryTaskStore _store = new();
    private readonly InMemoryRunBook _runs;
    private readonly BulkCancelTasksHandler _sut;

    public BulkCancelTasksHandlerTests()
    {
        _runs = new InMemoryRunBook(_store);
        var cascade = new TaskCancelCascade(_runs, _runs, new RecordingFiringStarts(), _store,
            new RecordingStatusNotifier(), new CapturingLogger<TaskCancelCascade>());
        _sut = new BulkCancelTasksHandler(_store, _store, cascade);
    }

    [Fact]
    public async Task CancelsEveryQueuedTask()
    {
        var queued = new[] { _store.Seed(FactoryTaskStatus.Queued), _store.Seed(FactoryTaskStatus.Queued) };
        var running = _store.Seed(FactoryTaskStatus.Running);

        var result = await _sut.Handle(new BulkCancelTasksCommand(FactoryTaskStatus.Queued), default);

        Assert.Equal(2, result.Value);
        Assert.All(queued, t => Assert.Equal(FactoryTaskStatus.Cancelled, t.Status));
        Assert.Equal(FactoryTaskStatus.Running, running.Status);
    }

    // A bulk UPDATE would leave each Running task's worker executing a run nobody owns.
    [Fact]
    public async Task CancelsTheRunOfEveryRunningTask()
    {
        var first = _store.Seed(FactoryTaskStatus.Running);
        var second = _store.Seed(FactoryTaskStatus.Running);
        var firstRun = _runs.Open(first);
        var secondRun = _runs.Open(second);

        var result = await _sut.Handle(new BulkCancelTasksCommand(FactoryTaskStatus.Running), default);

        Assert.Equal(2, result.Value);
        Assert.Equal(RunStatus.Cancelled, _runs.Get(firstRun.Id).Status);
        Assert.Equal(RunStatus.Cancelled, _runs.Get(secondRun.Id).Status);
        Assert.All(new[] { first, second }, t => Assert.Equal(FactoryTaskStatus.Cancelled, t.Status));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Hold)]
    [InlineData(FactoryTaskStatus.Completed)]
    public async Task RefusesAStatusThatIsNotQueuedOrRunning(FactoryTaskStatus status)
    {
        var result = await _sut.Handle(new BulkCancelTasksCommand(status), default);

        Assert.True(result.IsFailure);
    }
}
