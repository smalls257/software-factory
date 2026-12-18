using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/attention")]
public class AttentionController(IAttentionRepository attention) : ControllerBase
{
    [HttpPost]
    public async Task<IActionResult> Create([FromBody] CreateAttentionRequest body, CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(body.Message))
            return BadRequest(new { error = "message is required" });
        var target = AttentionRunResolver.Resolve(body.RunId);
        if (target.RunId is not { } runId)
            return BadRequest(new { error = target.Error });
        var taskTarget = AttentionRunResolver.ResolveTask(body.TaskId);
        if (taskTarget.RunId is not { } taskId)
            return BadRequest(new { error = taskTarget.Error });
        var item = await attention.CreateAsync(new AttentionItem
        {
            Id = Guid.NewGuid(),
            RunId = runId,
            TaskId = taskId,
            Node = body.Node ?? "operator",
            EventType = body.EventType ?? "attention_raised",
            Message = body.Message,
            Metadata = body.Metadata is null ? null : JsonSerializer.Serialize(body.Metadata),
            CreatedAt = DateTime.UtcNow,
        }, ct);
        return Created($"/api/attention/{item.Id}", item);
    }

    [HttpGet]
    public async Task<IActionResult> List(
        [FromQuery] bool? resolved = null,
        [FromQuery] string? eventType = null,
        [FromQuery] Guid? taskId = null,
        [FromQuery] int limit = 50,
        CancellationToken ct = default)
    {
        var items = await attention.ListAsync(resolved, eventType, taskId, limit, ct);
        return Ok(items);
    }

    [HttpGet("count")]
    public async Task<IActionResult> UnresolvedCount(CancellationToken ct = default)
    {
        var count = await attention.UnresolvedCountAsync(ct);
        return Ok(new { count });
    }

    [HttpPost("{id}/resolve")]
    public async Task<IActionResult> Resolve(Guid id, CancellationToken ct = default)
    {
        await attention.ResolveAsync(id, "manual", ct);
        return NoContent();
    }
}

public sealed record CreateAttentionRequest(
    [property: JsonPropertyName("run_id")] string? RunId,
    [property: JsonPropertyName("task_id")] string? TaskId,
    [property: JsonPropertyName("node")] string? Node,
    [property: JsonPropertyName("event_type")] string? EventType,
    [property: JsonPropertyName("message")] string Message,
    [property: JsonPropertyName("metadata")] Dictionary<string, object?>? Metadata = null);
