namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Manages per-(project, role) conversations through a long-lived pi process pool.
/// Each role's pi process persists across turns, amortizing startup cost and preserving
/// conversation context at the process level.
/// </summary>
public interface IConversationProcessManager
{
    /// <summary>
    /// Prepares a session context for the given project/role.
    /// If a session already exists for the same conversationId, it is reused.
    /// </summary>
    Task EnsureStartedAsync(
        Guid projectId,
        string role,
        Guid conversationId,
        string orchestratorUrl,
        Func<string, Task>? onToken,
        CancellationToken ct,
        string? providerOverride = null,
        string? modelOverride = null,
        IReadOnlyDictionary<string, string>? extraTemplateParams = null);

    /// <summary>
    /// Enqueues a message to the pooled pi process for the given project/role. The reply
    /// reaches the caller through the pending-turn store; persisting the user message is always
    /// the caller's responsibility.
    /// </summary>
    Task SendMessageAsync(
        Guid projectId, string role, string message, CancellationToken ct);
}
