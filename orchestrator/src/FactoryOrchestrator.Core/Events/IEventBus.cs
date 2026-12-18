namespace FactoryOrchestrator.Core.Events;

public interface IEventBus
{
    Task<string> PublishAsync(string stream, FactoryEvent evt, CancellationToken ct = default);

    IAsyncEnumerable<EventMessage> SubscribeAsync(
        string stream,
        string group,
        string consumer,
        CancellationToken ct);

    Task AckAsync(string stream, string group, string eventId, CancellationToken ct = default);

    Task DeadLetterAsync(string stream, FactoryEvent evt, string reason, CancellationToken ct = default);

    Task<long> PendingCountAsync(string stream, string group, CancellationToken ct = default);
}
