namespace FactoryOrchestrator.Core;

public static class Cancellation
{
    // An OperationCanceledException is the caller's own cancellation only while the caller's
    // token is cancelled. Raised under a live token it came from a timeout further down (a
    // describe bounded by its own CancelAfter, an HttpClient timeout): an ordinary failure of
    // that step. A catch that let every OperationCanceledException through would let such a
    // timeout escape a BackgroundService's ExecuteAsync and stop the host.
    public static bool IsCancellationOf(this Exception ex, CancellationToken callerToken) =>
        ex is OperationCanceledException && callerToken.IsCancellationRequested;
}
