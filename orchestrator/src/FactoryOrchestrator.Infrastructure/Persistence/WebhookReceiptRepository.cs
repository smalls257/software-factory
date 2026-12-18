using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class WebhookReceiptRepository(NpgsqlDataSource dataSource) : IWebhookReceiptRepository
{
    public async Task RecordAsync(string sourceKey, string eventKind, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(new CommandDefinition("""
            INSERT INTO webhook_event_receipts (source_key, event_kind, last_received_at) VALUES (lower(@sourceKey), @eventKind, now())
            ON CONFLICT (source_key, event_kind) DO UPDATE SET last_received_at = EXCLUDED.last_received_at
            """, new { sourceKey, eventKind }, cancellationToken: ct));
    }

    public async Task<DateTime?> LastReceivedAsync(string sourceKey, string eventKind, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        return await conn.ExecuteScalarAsync<DateTime?>(new CommandDefinition(
            "SELECT last_received_at FROM webhook_event_receipts WHERE source_key = lower(@sourceKey) AND event_kind = @eventKind",
            new { sourceKey, eventKind }, cancellationToken: ct));
    }
}
