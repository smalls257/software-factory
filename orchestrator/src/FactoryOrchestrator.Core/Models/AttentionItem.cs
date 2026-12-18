namespace FactoryOrchestrator.Core.Models;

public record AttentionItem
{
    public Guid Id { get; init; }
    public Guid RunId { get; init; }
    public Guid TaskId { get; init; }
    public string Node { get; init; } = "";
    public string EventType { get; init; } = "";
    public string Message { get; init; } = "";
    public string? Metadata { get; init; }
    public bool Resolved { get; init; }
    public DateTime? ResolvedAt { get; init; }
    public string? ResolvedBy { get; init; }
    public DateTime CreatedAt { get; init; }
}
