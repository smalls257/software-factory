using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Threading.Channels;
using FactoryOrchestrator.Core.Events;

namespace FactoryOrchestrator.Infrastructure.Events;

/// <summary>
/// In-process event bus using System.Threading.Channels.
/// Used for local development and testing — no Redis required.
///
/// Fan-out: each subscriber gets its own channel, so all subscribers receive
/// every message on their subscribed stream (matches Redis Streams consumer-group semantics
/// where different groups each see all messages).
/// </summary>
public class InMemoryEventBus : IEventBus
{
    // stream → list of per-subscriber channels
    private readonly Dictionary<string, List<Channel<EventMessage>>> _subscribers = new();
    private readonly Lock _lock = new();
    private long _sequence = 0;

    public Task<string> PublishAsync(string stream, FactoryEvent evt, CancellationToken ct = default)
    {
        var id = Interlocked.Increment(ref _sequence).ToString();
        var message = new EventMessage(id, evt);

        lock (_lock)
        {
            if (_subscribers.TryGetValue(stream, out var channels))
                foreach (var ch in channels)
                    ch.Writer.TryWrite(message);
        }

        return Task.FromResult(id);
    }

    public async IAsyncEnumerable<EventMessage> SubscribeAsync(
        string stream,
        string group,
        string consumer,
        [EnumeratorCancellation] CancellationToken ct)
    {
        var channel = Channel.CreateUnbounded<EventMessage>();

        lock (_lock)
        {
            if (!_subscribers.TryGetValue(stream, out var list))
            {
                list = [];
                _subscribers[stream] = list;
            }
            list.Add(channel);
        }

        try
        {
            await foreach (var message in channel.Reader.ReadAllAsync(ct))
                yield return message;
        }
        finally
        {
            lock (_lock)
            {
                if (_subscribers.TryGetValue(stream, out var list))
                    list.Remove(channel);
            }
        }
    }

    public Task AckAsync(string stream, string group, string eventId, CancellationToken ct = default) =>
        Task.CompletedTask;

    // No PEL in-process, but a poison event must still land somewhere visible rather than
    // vanish — republish it onto the dead stream so subscribers/tests can observe it (#5).
    public Task DeadLetterAsync(string stream, FactoryEvent evt, string reason, CancellationToken ct = default) =>
        PublishAsync($"{stream}:dead", evt, ct);

    // No consumer-group PEL in-process — nothing can be stuck pending here.
    public Task<long> PendingCountAsync(string stream, string group, CancellationToken ct = default) =>
        Task.FromResult(0L);

    /// <summary>Helper for publishing typed payloads from within the process.</summary>
    public Task<string> PublishAsync(string stream, string type, string runId, object payload, CancellationToken ct = default)
    {
        var evt = new FactoryEvent(
            type,
            runId,
            JsonDocument.Parse(JsonSerializer.Serialize(payload)),
            DateTime.UtcNow);
        return PublishAsync(stream, evt, ct);
    }
}
