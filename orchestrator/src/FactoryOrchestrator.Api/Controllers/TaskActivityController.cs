using FactoryOrchestrator.Application.Tasks;
using Mediator;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/tasks/{id:guid}/activity")]
public sealed class TaskActivityController(IMediator mediator) : ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> Get(
        Guid id,
        [FromQuery] long afterSeq = 0,
        [FromQuery] int limit = 500,
        CancellationToken ct = default)
    {
        // Clamp to a sane upper bound so a single client request can't drag the orchestrator
        // into pulling tens of thousands of chunks across multiple runs.
        var entries = await mediator.Send(
            new GetTaskActivityQuery(id, afterSeq, Math.Clamp(limit, 1, 2000)), ct);
        return Ok(entries);
    }
}
