using FactoryOrchestrator.Core.Execution;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Hubs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.SignalR;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// Telemetry, step/cycle recording, output streaming, and PR metadata sub-resources for a run.
/// </summary>
[ApiController]
[Route("api/runs")]
public class RunArtifactsController(
    IRunRepository runRepo,
    IRunOutputRepository runOutputRepo,
    IHubContext<RunHub> hub,
    ILogger<RunArtifactsController> logger) : ControllerBase
{
    [HttpGet("{id:guid}/logs")]
    public async Task<IActionResult> GetLogs(Guid id, CancellationToken ct)
    {
        var runMaybe = await runRepo.GetByIdAsync(id, ct);
        return runMaybe.HasNoValue ? NotFound() : Ok(new { logs = runMaybe.Value.AgentOutput ?? "" });
    }

    /// <summary>
    /// Persist the PR URL for a run immediately after creation so the frontend
    /// can show the link while the run is waiting at a human gate.
    /// </summary>
    [HttpPatch("{id:guid}/pr-url")]
    public async Task<IActionResult> SavePrUrl(Guid id, [FromBody] SavePrUrlRequest request, CancellationToken ct)
    {
        // The PR url column only: a read-then-whole-row write would reopen a run that ended
        // between the two.
        if (!await runRepo.SetPrUrlAsync(id, request.PrUrl, ct)) return NotFound();
        await hub.Clients.Group($"run:{id}").SendAsync(
            "PrUrlSaved",
            new { runId = id.ToString(), prUrl = request.PrUrl },
            ct);
        return NoContent();
    }

    [HttpGet("{id:guid}/steps")]
    public async Task<IActionResult> GetSteps(Guid id, CancellationToken ct) =>
        Ok(await runRepo.ListStepsAsync(id, ct));

    [HttpGet("{id:guid}/cycles")]
    public async Task<IActionResult> GetCycles(Guid id, CancellationToken ct)
    {
        if ((await runRepo.GetByIdAsync(id, ct)).HasNoValue) return NotFound();
        return Ok((await runRepo.GetCyclesAsync(id, ct)).Select(CycleStateRedaction.WithoutProviderEnv));
    }

    /// <summary>
    /// Create a run_step record from the Python worker. Returns { id } so the worker
    /// can update the same row on completion.
    /// </summary>
    [HttpPost("{id:guid}/steps")]
    public async Task<IActionResult> CreateStep(Guid id, [FromBody] CreateStepRequest request, CancellationToken ct)
    {
        var created = await runRepo.AddStepAsync(new RunStep
        {
            RunId = id,
            NodeName = request.NodeName,
            Status = request.Status,
            CommitSha = request.CommitSha,
            Metadata = request.Metadata?.GetRawText(),
            CycleNumber = request.CycleNumber,
        }, ct);
        return Ok(new { id = created.Id });
    }

    [HttpPatch("{id:guid}/steps/{stepId:guid}")]
    public async Task<IActionResult> UpdateStep(Guid id, Guid stepId, [FromBody] UpdateStepRequest request, CancellationToken ct)
    {
        var stepMaybe = await runRepo.GetStepAsync(stepId, ct);
        if (stepMaybe.HasNoValue || stepMaybe.Value.RunId != id) return NotFound();
        var step = stepMaybe.Value;
        step.Status = request.Status;
        if (request.CommitSha is not null) step.CommitSha = request.CommitSha;
        step.Metadata = request.Metadata?.GetRawText();
        step.Output = request.Output;
        await runRepo.UpdateStepAsync(step, ct);
        return Ok(new { id = step.Id });
    }

    [HttpPost("{id:guid}/output")]
    public async Task<IActionResult> PostOutput(Guid id, [FromBody] PostOutputRequest request, CancellationToken ct)
    {
        if (request.Chunks == null || !request.Chunks.Any())
            return Ok();

        // Thinking tokens are broadcast live but not persisted — they flood
        // the 500-chunk DB window and push out meaningful output.
        var persistable = request.Chunks.Where(c => c.Stream != "thinking").ToList();
        if (persistable.Count > 0)
            await runOutputRepo.AppendAsync(id, persistable, ct);

        var group = hub.Clients.Group($"run:{id}");
        foreach (var chunk in request.Chunks)
        {
            await group.SendAsync("OutputProduced", new
            {
                runId = id.ToString(),
                stream = chunk.Stream,
                chunk = chunk.Content,
                node = chunk.Node,
                cycleNumber = chunk.CycleNumber,
            }, ct);
        }

        return Ok();
    }

    [HttpGet("{id:guid}/output")]
    public async Task<IActionResult> GetOutput(Guid id, [FromQuery] long after = 0, CancellationToken ct = default)
    {
        var result = await runOutputRepo.GetAfterAsync(id, after, 500, ct);
        var total = await runOutputRepo.CountAsync(id, ct);
        return Ok(new { chunks = result.Chunks, lastSeq = result.LastSeq, total });
    }

    [HttpGet("{id:guid}/webhooks")]
    public async Task<IActionResult> GetRunWebhooks(
        Guid id, [FromServices] IWebhookEventRepository webhookEvents, CancellationToken ct)
    {
        var runMaybe = await runRepo.GetByIdAsync(id, ct);
        if (runMaybe.HasNoValue) return NotFound();

        var (repo, prNumber) = RunPrWebhookMapper.ParsePrUrl(runMaybe.Value.PrUrl);
        if (repo is null || prNumber is null) return Ok(Array.Empty<object>());

        var events = await webhookEvents.ListByPrAsync(repo, prNumber.Value, ct);
        return Ok(events.Select(RunPrWebhookMapper.ToWebhookDto));
    }

    [HttpGet("{id:guid}/pr-summary")]
    public async Task<IActionResult> GetPrSummary(
        Guid id, [FromServices] IGitHubPrService gitHubPr, CancellationToken ct)
    {
        var runMaybe = await runRepo.GetByIdAsync(id, ct);
        if (runMaybe.HasNoValue) return NotFound();

        var (repo, prNumber) = RunPrWebhookMapper.ParsePrUrl(runMaybe.Value.PrUrl);
        // JsonResult serializes a literal JSON null with 200 OK instead of rewriting Ok(null)
        // to 204 No Content, preserving PR-exists / no-PR-yet / fetch-failed distinction.
        if (repo is null || prNumber is null) return new JsonResult(null) { StatusCode = StatusCodes.Status200OK };

        try
        {
            return Ok(await gitHubPr.GetPullRequestSummaryAsync(repo, prNumber.Value, ct));
        }
        catch (HttpRequestException ex)
        {
            logger.LogWarning(ex, "Failed to fetch PR summary for {Repo}#{Pr}", repo, prNumber);
            return StatusCode(StatusCodes.Status502BadGateway);
        }
    }
}
