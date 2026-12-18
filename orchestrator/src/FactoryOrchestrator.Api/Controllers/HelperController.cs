using FactoryOrchestrator.Application.Chat;
using Mediator;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
public sealed class HelperController(IMediator mediator, IConfiguration configuration) : ControllerBase
{
    // HelperOrchestratorUrl is the address helper containers reach us on (a compose service name); the public
    // OrchestratorUrl stays what run-tracker comments link to.
    // Not the request's Host: behind the frontend proxy that is the proxy's address, which the
    // Copilot's tool server cannot reach the orchestrator through.
    private string OrchestratorUrl =>
        configuration["HelperOrchestratorUrl"] ?? configuration["OrchestratorUrl"] ?? throw new InvalidOperationException("OrchestratorUrl is not configured");

    [HttpPost("api/helper/chat")]
    public async Task<IActionResult> Chat([FromBody] HelperChatRequest req, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(req.Message))
            return BadRequest("message is required");

        try
        {
            var result = await mediator.Send(new SendHelperMessageCommand(
                Message: req.Message,
                OrchestratorUrl: OrchestratorUrl,
                PageContext: req.Context ?? "{}",
                ConversationId: req.ConversationId,
                Provider: req.Provider,
                Model: req.Model), ct);

            return Ok(result);
        }
        catch (KeyNotFoundException)
        {
            return NotFound();
        }
    }
}

public record HelperChatRequest(
    string Message,
    string? Context = null,
    Guid? ConversationId = null,
    string? Provider = null,
    string? Model = null);
