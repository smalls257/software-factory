using System.Collections.Concurrent;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Chat;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using Mediator;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
public class ConversationsController(
    IConversationRepository conversations,
    IPendingTurnStore pendingTurnStore,
    ILogger<ConversationsController> logger) : ControllerBase
{
    private static readonly ConcurrentDictionary<Guid, DateTime> _recentlyCompleted = new();
    private static readonly TimeSpan _dedupeWindow = TimeSpan.FromSeconds(10);

    [HttpGet("api/conversations/{id:guid}/messages")]
    public async Task<IActionResult> GetMessages(Guid id, CancellationToken ct) =>
        Ok(await conversations.GetMessagesAsync(id, ct));

    [HttpGet("api/projects/{id:guid}/conversations")]
    public async Task<IActionResult> GetConversation(Guid id, [FromQuery] string role = "helper", CancellationToken ct = default)
    {
        var convMaybe = await conversations.GetLatestForProjectAsync(id, role, ct);
        return convMaybe.HasNoValue ? Ok(new { messages = Array.Empty<object>() }) : Ok(convMaybe.Value);
    }

    [HttpDelete("api/projects/{id:guid}/conversations")]
    public async Task<IActionResult> ClearConversation(
        Guid id, [FromQuery] string role = "helper", CancellationToken ct = default)
    {
        await conversations.ClearConversationAsync(id, role, ct);
        return NoContent();
    }

    [HttpPost("api/conversations/{id:guid}/submit")]
    public async Task<IActionResult> Submit(Guid id, [FromBody] SubmitAgentResponseRequest req, CancellationToken ct)
    {
        if (_recentlyCompleted.TryGetValue(id, out var completedAt) && DateTime.UtcNow - completedAt < _dedupeWindow)
        {
            logger.LogDebug("Ignoring duplicate log_response for conversation {Id} (within dedupe window)", id);
            return Ok(new { submitted = true, conversationId = id, duplicate = true });
        }

        if (pendingTurnStore.Complete(id, req.Response, req.MetadataJson))
        {
            _recentlyCompleted[id] = DateTime.UtcNow;
            _ = Task.Delay(_dedupeWindow).ContinueWith(_ => _recentlyCompleted.TryRemove(id, out var __));
        }
        else
        {
            await HandleTerminalSubmitAsync(id, req, ct);
        }

        return Ok(new { submitted = true, conversationId = id });
    }

    private async Task HandleTerminalSubmitAsync(
        Guid conversationId, SubmitAgentResponseRequest req, CancellationToken ct)
    {
        if ((await conversations.GetByIdAsync(conversationId, ct)).HasNoValue)
        {
            logger.LogWarning("Terminal submit: conversation {ConvId} not found", conversationId);
            return;
        }
        pendingTurnStore.TakeAbandoned(conversationId);
        await conversations.AddMessageAsync(new ConversationMessage
        {
            ConversationId = conversationId,
            Role = "assistant",
            Content = req.Response,
            Metadata = req.MetadataJson,
        }, ct);
    }
}
