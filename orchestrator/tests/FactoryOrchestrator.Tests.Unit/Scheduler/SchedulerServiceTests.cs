using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Scheduler;
using FactoryOrchestrator.Tests.Unit.Tasks;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Scheduler;

public class SchedulerServiceTests
{
    private readonly InMemoryTaskStore _store;
    private readonly FakeRunStarter _starter;
    private readonly CapturingLogger<SchedulerService> _log = new();

    public SchedulerServiceTests()
    {
        _store = new InMemoryTaskStore { MaxConcurrency = 2 };
        _starter = new FakeRunStarter();
    }

    private SchedulerService Sut() => new(_store, _store, _starter,
        Options.Create(new SchedulerOptions { MaxConcurrency = 2, PollingIntervalSeconds = 999 }), _log);

    [Fact]
    public async Task ClaimsAQueuedTask_AndStartsItsRun()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);

        await Sut().RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Running, task.Status);
        Assert.Equal([task.Id], _starter.StartedTaskIds);
    }

    // The run records the claim it was started under, so only that run can release the task.
    [Fact]
    public async Task HandsTheStarterTheClaimItMade()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);

        await Sut().RunCycleAsync(default);

        var claim = (await _store.GetClaimStateAsync(task.Id))!.Value.ClaimId;
        Assert.NotNull(claim);
        Assert.Equal(claim, _starter.ClaimSeenAtStart[task.Id]);
    }

    [Theory]
    [InlineData(RunStartError.NoLoopRef)]
    [InlineData(RunStartError.PinUnresolved)]
    public async Task FailsTheTask_WithTheReasonOnTheRow_WhenItCanNeverStart(RunStartError error)
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);
        _starter.Refuse(task.Id, new RunStartFailure(error, "loop x@9 not found"));

        await Sut().RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Failed, task.Status);
        Assert.Null(task.ClaimId);
        Assert.Contains("loop x@9 not found", task.FailureReason);
        Assert.Contains(_log.Entries, e => e.Level == LogLevel.Warning && e.Message.Contains(error.ToString()));
    }

    [Fact]
    public async Task RequeuesTheTask_AndLogsTheReason_WhenThePinStoreIsUnavailable()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);
        _starter.Refuse(task.Id, new RunStartFailure(RunStartError.PinStoreUnavailable, "503 from /pins"));

        await Sut().RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Queued, task.Status);
        Assert.Null(task.ClaimId);
        Assert.Null(task.FailureReason);
        Assert.Contains(_log.Entries, e => e.Level == LogLevel.Warning && e.Message.Contains("503 from /pins"));
    }

    [Fact]
    public async Task FailsTheTask_OnTheSixthUnavailablePinStore_WithTheLastReason()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);
        var sut = Sut();
        for (var attempt = 1; attempt <= 6; attempt++)
        {
            _starter.Refuse(task.Id, new RunStartFailure(RunStartError.PinStoreUnavailable, $"down #{attempt}"));
            await sut.RunCycleAsync(default);
            var expected = attempt < 6 ? FactoryTaskStatus.Queued : FactoryTaskStatus.Failed;
            Assert.Equal(expected, task.Status);
        }
        Assert.Contains("down #6", task.FailureReason);
    }

    [Fact]
    public async Task RequeuesTheTask_AndLogsTheException_WhenTheStarterThrows()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);
        _starter.Crash(task.Id, new InvalidOperationException("database down"));

        await Sut().RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Queued, task.Status);
        Assert.Contains(_log.Entries, e => e.Level == LogLevel.Error && e.Message.Contains(task.Id.ToString()));
    }

    [Fact]
    public async Task ARefusedTaskDoesNotStopTheCycle()
    {
        var refused = _store.Seed(FactoryTaskStatus.Queued);
        var next = _store.Seed(FactoryTaskStatus.Queued);
        _starter.Refuse(refused.Id, new RunStartFailure(RunStartError.PinUnresolved, "unpinned"));

        await Sut().RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Running, next.Status);
    }

    [Fact]
    public async Task StopsTheCycleWhenTheCapIsFull_StartingNothingFurther()
    {
        _store.Seed(FactoryTaskStatus.Running);
        _store.Seed(FactoryTaskStatus.Running);
        var waiting = _store.Seed(FactoryTaskStatus.Queued);

        await Sut().RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Queued, waiting.Status);
        Assert.Empty(_starter.StartedTaskIds);
    }

    // A task no longer Queued (held, or won by a submission) says nothing about capacity.
    [Fact]
    public async Task ATaskThatIsNoLongerClaimable_DoesNotEndTheCycle()
    {
        var gone = _store.Seed(FactoryTaskStatus.Queued);
        var next = _store.Seed(FactoryTaskStatus.Queued);
        var unblocked = await _store.GetQueuedUnblockedAsync();
        gone.Status = FactoryTaskStatus.Hold;

        await new SchedulerService(new StaleListing(unblocked), _store, _starter,
            Options.Create(new SchedulerOptions { MaxConcurrency = 2 }), _log).RunCycleAsync(default);

        Assert.Equal(FactoryTaskStatus.Running, next.Status);
        Assert.Equal(FactoryTaskStatus.Hold, gone.Status);
    }

    // Lists tasks as they were when read, before a concurrent writer moved one of them.
    private sealed class StaleListing(IReadOnlyList<FactoryTask> listed) : ITaskQueueQuery
    {
        public Task<IReadOnlyList<FactoryTask>> GetQueuedUnblockedAsync(CancellationToken ct = default) => Task.FromResult(listed);
        public Task<int> GetQueuedCountAsync(CancellationToken ct = default) => throw new NotSupportedException();
    }

    // Writes nothing but records what it was given, as the real starter's run would carry the claim.
    private sealed class FakeRunStarter : ITaskRunStarter
    {
        private readonly Dictionary<Guid, RunStartFailure> _refusals = new();
        private readonly Dictionary<Guid, Exception> _crashes = new();

        public List<Guid> StartedTaskIds { get; } = [];
        public Dictionary<Guid, Guid?> ClaimSeenAtStart { get; } = new();

        public void Refuse(Guid taskId, RunStartFailure failure) => _refusals[taskId] = failure;
        public void Crash(Guid taskId, Exception error) => _crashes[taskId] = error;

        public Task<Result<Guid, RunStartFailure>> StartAsync(FactoryTask task, CancellationToken ct = default)
        {
            if (_crashes.TryGetValue(task.Id, out var error))
                throw error;
            if (_refusals.TryGetValue(task.Id, out var refusal))
                return Task.FromResult(Result.Failure<Guid, RunStartFailure>(refusal));
            StartedTaskIds.Add(task.Id);
            ClaimSeenAtStart[task.Id] = task.ClaimId;
            return Task.FromResult(Result.Success<Guid, RunStartFailure>(Guid.NewGuid()));
        }
    }
}
