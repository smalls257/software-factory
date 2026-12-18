using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Exceptions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/runs")]
public class RunsController(
    IMediator mediator,
    ILogger<RunsController> logger) : ControllerBase
{
    [HttpPost]
    public async Task<IActionResult> Submit(
        [FromBody] SubmitRunRequest request,
        [FromServices] SubmitRunHandler handler)
    {
        // Not RequestAborted: once the handler has written the task row, a client hanging up
        // must not cancel the start and strand that task (the same "the row contract must
        // complete" rule as Trigger firing intake).
        var result = await handler.HandleAsync(request, CancellationToken.None);
        if (result.IsSuccess)
            return Accepted(result.Value.DashboardUrl, new
            {
                run_id = result.Value.RunId,
                task_id = result.Value.TaskId,
                dashboard_url = result.Value.DashboardUrl,
                placement = PlacementBody.From(result.Value.Placement),
            });

        return SubmitRunErrorHttpMapper.ToActionResult(result.Error);
    }

    [HttpGet]
    public async Task<IActionResult> List(
        [FromQuery] Guid? taskId,
        [FromQuery] string? status,
        [FromQuery] Guid? projectId = null,
        [FromQuery] string? loopRef = null,
        [FromQuery] string? search = null,
        [FromQuery] int page = 1,
        [FromQuery] int limit = 25,
        CancellationToken ct = default)
    {
        logger.LogInformation(
            "Listing runs taskId={TaskId} status={Status} projectId={ProjectId} loopRef={LoopRef} page={Page} limit={Limit}",
            taskId, status, projectId, loopRef, page, limit);
        var parsed = ParseStatusFilter(status);
        if (parsed.IsFailure) return BadRequest(parsed.Error);
        var query = new ListRunsQuery(taskId, parsed.Value, page, limit, projectId, loopRef, search);
        return Ok(await mediator.Send(query, ct));
    }

    // No filter is not an error; an unknown status is, so a typo cannot silently list every run.
    private static Result<RunStatus?> ParseStatusFilter(string? status)
    {
        if (string.IsNullOrEmpty(status)) return Result.Success<RunStatus?>(null);
        var parsed = RunStatusWire.Parse(status);
        return parsed.IsSuccess ? Result.Success<RunStatus?>(parsed.Value) : Result.Failure<RunStatus?>(parsed.Error);
    }

    [HttpGet("{id:guid}")]
    public async Task<IActionResult> Get(Guid id, CancellationToken ct)
    {
        var run = await mediator.Send(new GetRunQuery(id), ct);
        return run is null ? NotFound() : Ok(run);
    }

    [HttpGet("{id:guid}/tree")]
    public async Task<IActionResult> GetTree(Guid id, CancellationToken ct)
    {
        var tree = await mediator.Send(new GetRunTreeQuery(id), ct);
        return tree is null ? NotFound() : Ok(tree);
    }

    [HttpDelete("{id:guid}")]
    public async Task<IActionResult> Cancel(Guid id, CancellationToken ct)
    {
        var cancelled = await mediator.Send(new CancelRunCommand(id), ct);
        return cancelled.IsSuccess ? NoContent() : MapControlFailure(cancelled.Error);
    }

    [HttpPost("{id:guid}/approve-gate")]
    public async Task<IActionResult> ApproveGate(
        Guid id, [FromBody] GateDecisionRequest? body, CancellationToken ct)
    {
        var approved = await mediator.Send(new ApproveGateCommand(id, body?.Comment), ct);
        return approved.IsSuccess ? NoContent() : MapControlFailure(approved.Error);
    }

    [HttpPost("{id:guid}/reject-gate")]
    public async Task<IActionResult> RejectGate(
        Guid id, [FromBody] GateDecisionRequest? body, CancellationToken ct)
    {
        var rejected = await mediator.Send(new RejectGateCommand(id, body?.Comment), ct);
        return rejected.IsSuccess ? NoContent() : MapControlFailure(rejected.Error);
    }

    [HttpPost("{id:guid}/rewind")]
    public async Task<IActionResult> Rewind(Guid id, [FromBody] RewindRequest request, CancellationToken ct)
    {
        try
        {
            var rewind = await mediator.Send(new RewindRunCommand(id, request.StepId, request.StartNode), ct);
            return Ok(new { newRunId = rewind.NewRunId, sourceRunId = id, source = rewind.Source.ToString() });
        }
        catch (TriggerFiringTaskRerunException ex) { return Problem(StatusCodes.Status409Conflict, ex.Message); }
        catch (RewindTaskNotOwnedException ex) { return Problem(StatusCodes.Status409Conflict, ex.Message); }
        catch (KeyNotFoundException ex) { return NotFound(ex.Message); }
        catch (ArgumentException ex) { return BadRequest(ex.Message); }
        catch (InvalidOperationException ex) { return BadRequest(ex.Message); }
    }

    [HttpPost("{id:guid}/release-kept-sandbox")]
    public async Task<IActionResult> ReleaseKeptSandbox(Guid id, CancellationToken ct)
    {
        logger.LogInformation("Releasing kept sandbox of run {RunId}", id);
        var released = await mediator.Send(new ReleaseKeptSandboxCommand(id), ct);
        return ReleaseKeptSandboxHttpMapper.ToActionResult(released);
    }

    private IActionResult MapControlFailure(RunControlFailure failure) => failure.Kind switch
    {
        RunControlFailureKind.RunNotFound => NotFound(),
        _ => Problem(StatusCodes.Status409Conflict, failure.Detail),
    };

    private ObjectResult Problem(int status, string detail) =>
        StatusCode(status, new { detail });
}

/// The wire shape of where a run was placed; null for a repeat of an already-started submission.
public static class PlacementBody
{
    public static object? From(RunPlacement? placement) => placement is null
        ? null
        : new { sandbox_mode = placement.SandboxMode, engine = placement.Engine, engine_source = placement.EngineSourceWire };
}

/// The wire answer for each typed release outcome; the statuses are the contract the Studio reads.
public static class ReleaseKeptSandboxHttpMapper
{
    public static IActionResult ToActionResult(Result<ReleasedSandbox, ReleaseFailure> result) =>
        result.IsSuccess ? Released(result.Value) : Refused(result.Error);

    private static ObjectResult Released(ReleasedSandbox released) => new(new
    {
        outcome = released.Outcome == SandboxRelease.Deleted ? "released" : "already_gone",
        name = released.Name,
    }) { StatusCode = StatusCodes.Status200OK };

    private static ObjectResult Refused(ReleaseFailure failure) => failure.Kind switch
    {
        ReleaseFailureKind.RunNotFound => new(new { detail = failure.Detail }) { StatusCode = StatusCodes.Status404NotFound },
        ReleaseFailureKind.NothingKept => new(new { detail = failure.Detail }) { StatusCode = StatusCodes.Status409Conflict },
        _ => new(new { detail = failure.Detail }) { StatusCode = StatusCodes.Status502BadGateway },
    };
}
