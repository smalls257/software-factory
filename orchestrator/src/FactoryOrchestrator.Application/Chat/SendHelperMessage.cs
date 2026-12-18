using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Chat;

public record ChatMessageResult(
    Guid ConversationId,
    ConversationMessage UserMessage,
    ConversationMessage AssistantMessage);

public record SendHelperMessageCommand(
    string Message,
    string OrchestratorUrl,
    string PageContext,
    Guid? ConversationId = null,
    string? Provider = null,
    string? Model = null) : ICommand<ChatMessageResult>;

public sealed class SendHelperMessageHandler(
    IConversationRepository conversations,
    IConversationProcessManager processManager,
    IPendingTurnStore pendingTurnStore) : ICommandHandler<SendHelperMessageCommand, ChatMessageResult>
{
    private const int DefaultTimeoutSeconds = 300;
    private const string HelperRole = "helper";

    public async ValueTask<ChatMessageResult> Handle(SendHelperMessageCommand cmd, CancellationToken ct)
    {
        var conversation = await ResolveConversationAsync(cmd.ConversationId, ct);

        var userMessage = await conversations.AddMessageAsync(new ConversationMessage
        {
            ConversationId = conversation.Id,
            Role = "user",
            Content = cmd.Message,
        }, ct);

        await processManager.EnsureStartedAsync(
            Guid.Empty,
            HelperRole,
            conversation.Id,
            cmd.OrchestratorUrl,
            null,  // streaming deferred to v2
            ct,
            providerOverride: cmd.Provider,
            modelOverride: cmd.Model);

        // Register TCS before writing to stdin — avoids race where log_response fires
        // before WaitAsync has registered the completion source.
        var pendingTask = pendingTurnStore.WaitAsync(conversation.Id, DefaultTimeoutSeconds, ct);

        var messageWithContext = string.IsNullOrEmpty(cmd.PageContext)
            ? cmd.Message
            : $"[Page context: {cmd.PageContext}]\n\n{cmd.Message}";

        await processManager.SendMessageAsync(Guid.Empty, HelperRole, messageWithContext, ct);

        var (response, metadata) = await pendingTask;

        var assistantMessage = await conversations.AddMessageAsync(new ConversationMessage
        {
            ConversationId = conversation.Id,
            Role = "assistant",
            Content = response,
            Metadata = metadata,
        }, ct);

        // No phase transitions — helper is not project-scoped.
        return new ChatMessageResult(conversation.Id, userMessage, assistantMessage);
    }

    private async Task<Conversation> ResolveConversationAsync(Guid? conversationId, CancellationToken ct)
    {
        if (conversationId.HasValue)
        {
            var existing = await conversations.GetByIdAsync(conversationId.Value, ct);
            if (existing.HasNoValue)
                throw new KeyNotFoundException($"Conversation {conversationId.Value} not found");
            return existing.Value;
        }

        var latest = await conversations.GetLatestByRoleAsync(HelperRole, ct);
        if (latest.HasValue) return latest.Value;

        return await conversations.CreateAsync(new Conversation
        {
            AgentRole = HelperRole,
            ProjectId = null,
        }, ct);
    }
}
