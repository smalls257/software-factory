using FactoryOrchestrator.Core;

namespace FactoryOrchestrator.Tests.Unit.Core;

// Only the caller's own cancellation is let through a catch: a timeout further down, raised while
// the caller's token is live, is an ordinary failure of that step.
public class CancellationTests
{
    [Fact]
    public void ACancellationUnderACancelledCallerToken_IsTheCallers() =>
        Assert.True(new OperationCanceledException().IsCancellationOf(new CancellationToken(canceled: true)));

    [Fact]
    public void ACancellationUnderALiveCallerToken_IsATimeoutBelow_NotTheCallers() =>
        Assert.False(new TaskCanceledException("timed out").IsCancellationOf(CancellationToken.None));

    [Fact]
    public void AnyOtherException_IsNeverTheCallersCancellation() =>
        Assert.False(new InvalidOperationException().IsCancellationOf(new CancellationToken(canceled: true)));
}
