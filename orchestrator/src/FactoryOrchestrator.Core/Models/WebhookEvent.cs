using System.Text.Json;

namespace FactoryOrchestrator.Core.Models;

/// <summary>
/// Persisted record of a single GitHub webhook delivery received by the
/// orchestrator. Rows are idempotent on <see cref="DeliveryId"/> (GitHub
/// retries use the same id).
/// </summary>
public record WebhookEvent(
    Guid Id,
    string DeliveryId,
    string EventType,
    string? Action,
    string? Repo,
    int? PrNumber,
    DateTime ReceivedAt,
    bool Handled,
    string? HandlerResult,
    JsonDocument Payload);
