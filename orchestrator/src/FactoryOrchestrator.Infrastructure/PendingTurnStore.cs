using System.Collections.Concurrent;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure;

/// <inheritdoc cref="IPendingTurnStore"/>
public sealed class PendingTurnStore : IPendingTurnStore
{
    private readonly ConcurrentDictionary<Guid, TaskCompletionSource<PendingTurnResult>> _pending = new();
    private readonly ConcurrentDictionary<Guid, byte> _abandoned = new();

    public Task<PendingTurnResult> WaitAsync(
        Guid conversationId, int timeoutSeconds, CancellationToken ct)
    {
        var tcs = new TaskCompletionSource<PendingTurnResult>(
            TaskCreationOptions.RunContinuationsAsynchronously);

        if (!_pending.TryAdd(conversationId, tcs))
        {
            tcs.SetException(new InvalidOperationException(
                $"Already awaiting a response for conversation {conversationId}"));
            return tcs.Task;
        }

        _abandoned.TryRemove(conversationId, out _);

        // Remove and cancel if the caller's CancellationToken fires
        ct.Register(() =>
        {
            if (_pending.TryRemove(new(conversationId, tcs)))
            {
                _abandoned[conversationId] = 0;
                tcs.TrySetCanceled(ct);
            }
        });

        // Remove and fault if we hit the timeout
        _ = Task.Delay(TimeSpan.FromSeconds(timeoutSeconds), CancellationToken.None)
            .ContinueWith(_ =>
            {
                // Only this turn's own wait: the timer outlives a turn that was answered, and must
                // not end the next one.
                if (!_pending.TryRemove(new(conversationId, tcs))) return;
                _abandoned[conversationId] = 0;
                tcs.TrySetException(
                    new TimeoutException($"Agent did not call log_response within {timeoutSeconds}s"));
            }, TaskContinuationOptions.ExecuteSynchronously);

        return tcs.Task;
    }

    public bool Complete(Guid conversationId, string response, string? metadata)
    {
        if (!_pending.TryRemove(conversationId, out var tcs)) return false;
        tcs.TrySetResult(new PendingTurnResult(response, metadata));
        return true;
    }

    public bool TakeAbandoned(Guid conversationId) => _abandoned.TryRemove(conversationId, out _);
}
