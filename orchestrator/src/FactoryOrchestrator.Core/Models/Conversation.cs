namespace FactoryOrchestrator.Core.Models;

public class Conversation
{
    public Guid Id { get; set; }
    public Guid? ProjectId { get; set; }
    public string AgentRole { get; set; } = string.Empty;
    public string? Metadata { get; set; } // JSON — arbitrary per-conversation bag (e.g. sandbox handle)
    public DateTime CreatedAt { get; set; }

    public List<ConversationMessage> Messages { get; set; } = [];
}

public class ConversationMessage
{
    public Guid Id { get; set; }
    public Guid ConversationId { get; set; }
    public string Role { get; set; } = string.Empty; // "user", "assistant"
    public string Content { get; set; } = string.Empty;
    public string? Metadata { get; set; } // JSON
    public string? RawOutput { get; set; } // Full NDJSON from agent run
    public DateTime CreatedAt { get; set; }
}
