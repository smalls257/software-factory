using System.Text.Json;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Persists and retrieves GitHub webhook deliveries for observability. Writes
/// are idempotent on the X-GitHub-Delivery id (GitHub retries use the same id).
/// </summary>
public interface IWebhookEventRepository
{
    /// <summary>
    /// Records an incoming webhook. Returns the existing row's id when the
    /// delivery was already recorded (GitHub retry); inserts and returns a new
    /// id otherwise. Never throws on a duplicate.
    /// </summary>
    Task<Guid> RecordAsync(
        string deliveryId,
        string eventType,
        string? action,
        string? repo,
        int? prNumber,
        JsonDocument payload,
        CancellationToken ct);

    /// <summary>
    /// Updates the handler outcome once dispatch completes. Best-effort —
    /// callers should not fail the webhook if this throws.
    /// </summary>
    Task UpdateResultAsync(Guid id, bool handled, string result, CancellationToken ct);

    /// <summary>
    /// Returns all events recorded for a given PR, newest first.
    /// </summary>
    Task<IReadOnlyList<WebhookEvent>> ListByPrAsync(
        string repo, int prNumber, CancellationToken ct);
}
