using FactoryOrchestrator.Infrastructure;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

public class PendingTurnStoreTests
{
    private readonly PendingTurnStore _store = new();
    private readonly Guid _conversation = Guid.NewGuid();

    [Fact]
    public async Task ATurnNobodyWaitsForAnyMore_IsHandedToExactlyOneCaller()
    {
        await Assert.ThrowsAsync<TimeoutException>(() => _store.WaitAsync(_conversation, 0, default));

        Assert.False(_store.Complete(_conversation, "late", null));
        Assert.True(_store.TakeAbandoned(_conversation));
        Assert.False(_store.TakeAbandoned(_conversation));
    }

    [Fact]
    public async Task ACallerThatDisconnects_AlsoAbandonsTheTurn()
    {
        using var request = new CancellationTokenSource();
        var wait = _store.WaitAsync(_conversation, 60, request.Token);
        request.Cancel();

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => wait);
        Assert.True(_store.TakeAbandoned(_conversation));
    }

    [Fact]
    public async Task AnAnsweredTurn_IsNotAbandoned()
    {
        var wait = _store.WaitAsync(_conversation, 60, default);

        Assert.True(_store.Complete(_conversation, "hello", null));
        Assert.Equal("hello", (await wait).Response);
        Assert.False(_store.TakeAbandoned(_conversation));
    }

    [Fact]
    public async Task TheTimerOfAnAnsweredTurn_DoesNotEndTheNextOne()
    {
        _ = _store.WaitAsync(_conversation, 1, default);
        _store.Complete(_conversation, "first", null);
        var second = _store.WaitAsync(_conversation, 60, default);

        await Task.Delay(TimeSpan.FromSeconds(1.5));

        Assert.False(second.IsCompleted);
    }
}
