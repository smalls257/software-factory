using System.Collections.Concurrent;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Simulates ConversationProcessManager without spawning Python.
/// Records messages sent so tests can assert what the agent was told.
/// Default response (empty queue) is a canned "Acknowledged" reply.
/// </summary>
public class FakeConversationProcessManager(IPendingTurnStore pendingStore) : IConversationProcessManager
{
    private readonly ConcurrentQueue<AgentResponse> _behaviors = new();
    private readonly ConcurrentBag<AgentInvocation> _invocations = new();
    private readonly ConcurrentDictionary<(Guid, string), Guid> _activeConversations = new();

    public IReadOnlyList<AgentInvocation> Invocations => _invocations.ToList();

    public void Enqueue(AgentResponse response) => _behaviors.Enqueue(response);

    public void ClearBehaviors()
    {
        while (_behaviors.TryDequeue(out _)) { }
        _invocations.Clear();
        _activeConversations.Clear();
    }

    public Task EnsureStartedAsync(
        Guid projectId, string role, Guid conversationId, string orchestratorUrl,
        Func<string, Task>? onToken, CancellationToken ct,
        string? providerOverride = null, string? modelOverride = null,
        IReadOnlyDictionary<string, string>? extraTemplateParams = null)
    {
        _activeConversations[(projectId, role)] = conversationId;
        return Task.CompletedTask;
    }

    public async Task SendMessageAsync(Guid projectId, string role, string message, CancellationToken ct)
    {
        var conversationId = _activeConversations.TryGetValue((projectId, role), out var cid) ? cid : Guid.Empty;
        
        _invocations.Add(new AgentInvocation(projectId, conversationId, role, message, "") { OnToken = null });

        var response = _behaviors.TryDequeue(out var b)
            ? b
            : new AgentResponse("Acknowledged.", [], null, "Acknowledged.");

        // Simulate agent processing time, allowing the caller (the caller) to
        // finish awaiting the pending turn store before we resolve it.
        _ = Task.Run(async () =>
        {
            await Task.Delay(50, CancellationToken.None);
            pendingStore.Complete(conversationId, response.RawOutput ?? "Acknowledged.", response.Metadata);
        });

        await Task.CompletedTask;
    }
}

public record AgentInvocation(
    Guid ProjectId,
    Guid ConversationId,
    string Role,
    string Message,
    string OrchestratorUrl)
{
    public Func<string, Task>? OnToken { get; init; }
}

public record AgentResponse(
    string Response,
    IReadOnlyList<AgentAction> ActionsTaken,
    string? Metadata = null,
    string? RawOutput = null);

public record AgentAction(string Type, string? Description, string? EntityId);
