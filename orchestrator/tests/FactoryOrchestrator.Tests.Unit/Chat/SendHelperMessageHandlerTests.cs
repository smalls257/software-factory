using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Chat;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Chat;

public class SendHelperMessageHandlerTests
{
    private readonly IConversationRepository _conversations = Substitute.For<IConversationRepository>();
    private readonly IConversationProcessManager _processManager = Substitute.For<IConversationProcessManager>();
    private readonly IPendingTurnStore _pendingTurnStore = Substitute.For<IPendingTurnStore>();

    [Fact]
    public async Task Creates_conversation_with_null_project_id()
    {
        _conversations.GetLatestByRoleAsync("helper", Arg.Any<CancellationToken>())
            .Returns(Maybe<Conversation>.None);

        var newConv = new Conversation { Id = Guid.NewGuid(), AgentRole = "helper" };
        _conversations.CreateAsync(Arg.Any<Conversation>(), Arg.Any<CancellationToken>())
            .Returns(newConv);

        var userMsg = new ConversationMessage { Id = Guid.NewGuid(), Role = "user", Content = "What is a gate?" };
        _conversations.AddMessageAsync(Arg.Is<ConversationMessage>(m => m.Role == "user"), Arg.Any<CancellationToken>())
            .Returns(userMsg);

        _pendingTurnStore.WaitAsync(Arg.Any<Guid>(), Arg.Any<int>(), Arg.Any<CancellationToken>())
            .Returns(new PendingTurnResult("Gates pause the pipeline for approval.", null));

        var assistantMsg = new ConversationMessage { Id = Guid.NewGuid(), Role = "assistant", Content = "Gates pause the pipeline for approval." };
        _conversations.AddMessageAsync(Arg.Is<ConversationMessage>(m => m.Role == "assistant"), Arg.Any<CancellationToken>())
            .Returns(assistantMsg);

        var handler = new SendHelperMessageHandler(
            _conversations, _processManager, _pendingTurnStore);

        var cmd = new SendHelperMessageCommand(
            Message: "What is a gate?",
            OrchestratorUrl: "http://localhost:5085",
            PageContext: "{\"page\":\"pipeline\",\"elementType\":\"gate\",\"elementId\":\"g1\"}");

        var result = await handler.Handle(cmd, CancellationToken.None);

        Assert.Equal(newConv.Id, result.ConversationId);
        await _conversations.Received(1).CreateAsync(
            Arg.Is<Conversation>(c => c.ProjectId == null && c.AgentRole == "helper"),
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task Throws_KeyNotFoundException_when_explicit_conversation_id_not_found()
    {
        var missingId = Guid.NewGuid();
        _conversations.GetByIdAsync(missingId, Arg.Any<CancellationToken>())
            .Returns(Maybe<Conversation>.None);

        var handler = new SendHelperMessageHandler(
            _conversations, _processManager, _pendingTurnStore);

        var cmd = new SendHelperMessageCommand(
            Message: "hello",
            OrchestratorUrl: "http://localhost:5085",
            PageContext: "{}",
            ConversationId: missingId);

        await Assert.ThrowsAsync<KeyNotFoundException>(() =>
            handler.Handle(cmd, CancellationToken.None).AsTask());
    }

    [Fact]
    public async Task Reuses_existing_conversation_when_provided()
    {
        var existingConv = new Conversation { Id = Guid.NewGuid(), AgentRole = "helper" };
        _conversations.GetByIdAsync(existingConv.Id, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(existingConv));

        var userMsg = new ConversationMessage { Id = Guid.NewGuid(), Role = "user", Content = "hello" };
        _conversations.AddMessageAsync(Arg.Is<ConversationMessage>(m => m.Role == "user"), Arg.Any<CancellationToken>())
            .Returns(userMsg);

        _pendingTurnStore.WaitAsync(Arg.Any<Guid>(), Arg.Any<int>(), Arg.Any<CancellationToken>())
            .Returns(new PendingTurnResult("response", null));

        var assistantMsg = new ConversationMessage { Id = Guid.NewGuid(), Role = "assistant", Content = "response" };
        _conversations.AddMessageAsync(Arg.Is<ConversationMessage>(m => m.Role == "assistant"), Arg.Any<CancellationToken>())
            .Returns(assistantMsg);

        var handler = new SendHelperMessageHandler(
            _conversations, _processManager, _pendingTurnStore);

        var cmd = new SendHelperMessageCommand(
            Message: "hello",
            OrchestratorUrl: "http://localhost:5085",
            PageContext: "{}",
            ConversationId: existingConv.Id);

        var result = await handler.Handle(cmd, CancellationToken.None);

        Assert.Equal(existingConv.Id, result.ConversationId);
        await _conversations.DidNotReceive().CreateAsync(Arg.Any<Conversation>(), Arg.Any<CancellationToken>());
    }
}
