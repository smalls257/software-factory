using System.Text.Json;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// Postgres-backed implementation of <see cref="IWebhookEventRepository"/>.
/// Uses <c>INSERT ... ON CONFLICT DO NOTHING RETURNING id</c> for idempotent
/// writes; a second SELECT fetches the existing id when a retry hit the row.
/// </summary>
public class WebhookEventRepository(NpgsqlDataSource dataSource) : IWebhookEventRepository
{
    private NpgsqlConnection Connect() => dataSource.CreateConnection();

    public async Task<Guid> RecordAsync(
        string deliveryId,
        string eventType,
        string? action,
        string? repo,
        int? prNumber,
        JsonDocument payload,
        CancellationToken ct)
    {
        await using var conn = Connect();
        var inserted = await conn.ExecuteScalarAsync<Guid?>(new CommandDefinition(InsertSql,
            new { id = Guid.NewGuid(), deliveryId, eventType, action, repo, prNumber,
                  payload = payload.RootElement.GetRawText() },
            cancellationToken: ct));

        return inserted ?? await FetchExistingIdAsync(conn, deliveryId, ct);
    }

    public async Task UpdateResultAsync(Guid id, bool handled, string result, CancellationToken ct)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE webhook_events SET handled = @handled, handler_result = @result WHERE id = @id",
            new { id, handled, result },
            cancellationToken: ct));
    }

    public async Task<IReadOnlyList<WebhookEvent>> ListByPrAsync(
        string repo, int prNumber, CancellationToken ct)
    {
        await using var conn = Connect();
        var rows = await conn.QueryAsync<Row>(new CommandDefinition(
            """
            SELECT id AS "Id",
                   delivery_id AS "DeliveryId",
                   event_type AS "EventType",
                   action AS "Action",
                   repo AS "Repo",
                   pr_number AS "PrNumber",
                   received_at AS "ReceivedAt",
                   handled AS "Handled",
                   handler_result AS "HandlerResult",
                   payload AS "Payload"
              FROM webhook_events
             WHERE repo = @repo AND pr_number = @prNumber
             ORDER BY received_at DESC
            """,
            new { repo, prNumber },
            cancellationToken: ct));
        return rows.Select(ToWebhookEvent).ToList();
    }

    private static async Task<Guid> FetchExistingIdAsync(
        NpgsqlConnection conn, string deliveryId, CancellationToken ct) =>
        await conn.ExecuteScalarAsync<Guid>(new CommandDefinition(
            "SELECT id FROM webhook_events WHERE delivery_id = @deliveryId",
            new { deliveryId },
            cancellationToken: ct));

    private static WebhookEvent ToWebhookEvent(Row r) =>
        new(r.Id, r.DeliveryId, r.EventType, r.Action, r.Repo, r.PrNumber,
            r.ReceivedAt, r.Handled, r.HandlerResult, JsonDocument.Parse(r.Payload));

    private const string InsertSql = """
        INSERT INTO webhook_events
            (id, delivery_id, event_type, action, repo, pr_number, payload)
        VALUES
            (@id, @deliveryId, @eventType, @action, @repo, @prNumber, @payload::jsonb)
        ON CONFLICT (delivery_id) DO NOTHING
        RETURNING id
        """;

    /// <summary>
    /// Flat Dapper projection. Holds <c>payload</c> as raw text because Dapper
    /// cannot hydrate <see cref="JsonDocument"/> without a type handler.
    /// </summary>
    private sealed record Row(
        Guid Id,
        string DeliveryId,
        string EventType,
        string? Action,
        string? Repo,
        int? PrNumber,
        DateTime ReceivedAt,
        bool Handled,
        string? HandlerResult,
        string Payload);
}
