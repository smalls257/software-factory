using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public class ConversationRepository(NpgsqlDataSource dataSource) : IConversationRepository
{
    private NpgsqlConnection Connect() => dataSource.CreateConnection();

    public async Task<Maybe<Conversation>> GetByIdAsync(Guid id, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var conversation = await conn.QuerySingleOrDefaultAsync<Conversation>(
            "SELECT * FROM conversations WHERE id = @id", new { id });

        if (conversation is null) return Maybe<Conversation>.None;

        conversation.Messages = (await conn.QueryAsync<ConversationMessage>(
            "SELECT * FROM conversation_messages WHERE conversation_id = @id ORDER BY created_at ASC",
            new { id })).ToList();

        return Maybe<Conversation>.From(conversation);
    }

    public async Task<Maybe<Conversation>> GetLatestForProjectAsync(Guid projectId, string agentRole, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var conversation = await conn.QuerySingleOrDefaultAsync<Conversation>(
            "SELECT * FROM conversations WHERE project_id = @projectId AND agent_role = @agentRole ORDER BY created_at DESC LIMIT 1",
            new { projectId, agentRole });

        if (conversation is null) return Maybe<Conversation>.None;

        conversation.Messages = (await conn.QueryAsync<ConversationMessage>(
            "SELECT * FROM conversation_messages WHERE conversation_id = @id ORDER BY created_at ASC",
            new { id = conversation.Id })).ToList();

        return Maybe<Conversation>.From(conversation);
    }

    public async Task<Maybe<Conversation>> GetLatestByRoleAsync(string agentRole, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var row = await conn.QueryFirstOrDefaultAsync<Conversation>("""
            SELECT id, project_id AS ProjectId, agent_role AS AgentRole, created_at AS CreatedAt
            FROM conversations
            WHERE agent_role = @AgentRole AND project_id IS NULL
            ORDER BY created_at DESC
            LIMIT 1
            """, new { AgentRole = agentRole });

        return row is null ? Maybe<Conversation>.None : Maybe.From(row);
    }

    public async Task<Conversation> CreateAsync(Conversation conversation, CancellationToken ct = default)
    {
        conversation.Id = Guid.NewGuid();
        conversation.CreatedAt = DateTime.UtcNow;

        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO conversations (id, project_id, agent_role, created_at)
            VALUES (@Id, @ProjectId, @AgentRole, @CreatedAt)
            """, new { conversation.Id, conversation.ProjectId, conversation.AgentRole, conversation.CreatedAt });

        return conversation;
    }

    public async Task<ConversationMessage> AddMessageAsync(ConversationMessage message, CancellationToken ct = default)
    {
        message.Id = Guid.NewGuid();
        message.CreatedAt = DateTime.UtcNow;

        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO conversation_messages (id, conversation_id, role, content, metadata, raw_output, created_at)
            VALUES (@Id, @ConversationId, @Role, @Content, @Metadata::jsonb, @RawOutput, @CreatedAt)
            """, new { message.Id, message.ConversationId, message.Role, message.Content, message.Metadata, message.RawOutput, message.CreatedAt });

        return message;
    }

    public async Task<IReadOnlyList<ConversationMessage>> GetMessagesAsync(Guid conversationId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var messages = await conn.QueryAsync<ConversationMessage>(
            "SELECT * FROM conversation_messages WHERE conversation_id = @conversationId ORDER BY created_at ASC",
            new { conversationId });
        return messages.ToList();
    }

    public async Task ClearConversationAsync(Guid projectId, string agentRole, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            DELETE FROM conversation_messages
            WHERE conversation_id IN (
                SELECT id FROM conversations
                WHERE project_id = @projectId AND agent_role = @agentRole
            )
            """, new { projectId, agentRole });

        await conn.ExecuteAsync("""
            DELETE FROM conversations
            WHERE project_id = @projectId AND agent_role = @agentRole
            """, new { projectId, agentRole });
    }
}
