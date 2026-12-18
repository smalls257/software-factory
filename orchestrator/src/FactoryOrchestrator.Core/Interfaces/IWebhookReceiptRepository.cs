namespace FactoryOrchestrator.Core.Interfaces;

public interface IWebhookReceiptRepository
{
    Task RecordAsync(string sourceKey, string eventKind, CancellationToken ct = default);
    Task<DateTime?> LastReceivedAsync(string sourceKey, string eventKind, CancellationToken ct = default);
}
