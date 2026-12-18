namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Outcome of a completed pending turn resolved when the agent calls log_response.
/// </summary>
public sealed record PendingTurnResult(string Response, string? Metadata);

/// <summary>
/// Bridges the log_response MCP tool (HTTP POST) to the awaiting SendChatMessage handler.
/// When the agent calls log_response, the controller calls Complete(), unblocking WaitAsync().
/// </summary>
public interface IPendingTurnStore
{
    /// <summary>
    /// Registers a TaskCompletionSource for the given conversation and returns its Task.
    /// The task completes when Complete() is called (agent called log_response)
    /// or is cancelled/timed-out otherwise.
    /// Must be called BEFORE writing the message to the process stdin.
    /// </summary>
    Task<PendingTurnResult> WaitAsync(
        Guid conversationId, int timeoutSeconds, CancellationToken ct);

    /// <summary>
    /// Called by the /submit endpoint when the agent calls log_response.
    /// Resolves the pending Task registered by WaitAsync.
    /// Returns false if no pending task exists for the conversationId.
    /// </summary>
    bool Complete(Guid conversationId, string response, string? metadata);

    /// <summary>
    /// True once for a turn whose caller stopped waiting before the answer came. Whoever gets
    /// true must store the answer, because nobody else will.
    /// </summary>
    bool TakeAbandoned(Guid conversationId);
}
