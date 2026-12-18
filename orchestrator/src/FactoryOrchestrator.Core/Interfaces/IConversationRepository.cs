using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface IConversationRepository
{
    Task<Maybe<Conversation>> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<Maybe<Conversation>> GetLatestForProjectAsync(Guid projectId, string agentRole, CancellationToken ct = default);
    Task<Maybe<Conversation>> GetLatestByRoleAsync(string agentRole, CancellationToken ct = default);
    Task<Conversation> CreateAsync(Conversation conversation, CancellationToken ct = default);

    // Messages
    Task<ConversationMessage> AddMessageAsync(ConversationMessage message, CancellationToken ct = default);
    Task<IReadOnlyList<ConversationMessage>> GetMessagesAsync(Guid conversationId, CancellationToken ct = default);

    // Conversation management
    Task ClearConversationAsync(Guid projectId, string agentRole, CancellationToken ct = default);

}
