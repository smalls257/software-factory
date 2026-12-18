using System.Text.Json;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Exceptions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;
using Microsoft.AspNetCore.Mvc.ModelBinding;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/tasks")]
public class TasksController(
    IMediator mediator,
    ITaskDependencyGraph depGraph,
    ITaskProjectAssignment projectAssignment) : ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> List(
        [FromQuery] string? status,
        [FromQuery] string? repo,
        [FromQuery] Guid? projectId,
        [FromQuery] string? title,
        [FromQuery] int? limit,
        [FromQuery] int? offset,
        [FromQuery] bool includeDeps = false,
        CancellationToken ct = default)
    {
        FactoryTaskStatus? parsedStatus = Enum.TryParse<FactoryTaskStatus>(status, ignoreCase: true, out var s) ? s : null;
        var result = await mediator.Send(new ListTasksQuery(parsedStatus, repo, projectId, title, limit, offset), ct);

        if (!includeDeps)
            return Ok(result);

        // Include unmet dependency counts for queued tasks
        var queuedIds = result.Where(t => t.Status == FactoryTaskStatus.Queued).Select(t => t.Id).ToList();
        var blockedBy = queuedIds.Count > 0
            ? await depGraph.GetUnmetDependencyCountsAsync(queuedIds, ct)
            : new Dictionary<Guid, int>();

        return Ok(new { tasks = result, blockedBy = blockedBy.ToDictionary(kv => kv.Key.ToString(), kv => kv.Value) });
    }

    [HttpGet("{id:guid}")]
    public async Task<IActionResult> Get(Guid id, CancellationToken ct)
    {
        var task = await mediator.Send(new GetTaskQuery(id), ct);
        return task is null ? NotFound() : Ok(task);
    }

    [HttpGet("{id:guid}/dependencies")]
    public async Task<IActionResult> GetDependencies(Guid id, CancellationToken ct)
    {
        var deps = await depGraph.GetDependenciesAsync(id, ct);
        return Ok(deps);
    }

    [HttpDelete("{id:guid}/dependencies/{dependsOnId:guid}")]
    public async Task<IActionResult> RemoveDependency(Guid id, Guid dependsOnId, CancellationToken ct)
    {
        await mediator.Send(new RemoveTaskDependencyCommand(id, dependsOnId), ct);
        return NoContent();
    }

    [HttpPost]
    public async Task<IActionResult> Create([FromBody] CreateTaskRequest req, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(req.Repo))        return BadRequest("repo is required");
        if (string.IsNullOrWhiteSpace(req.LoopRef))     return BadRequest("loopRef is required");
        if (string.IsNullOrWhiteSpace(req.Description)) return BadRequest("description is required");

        var created = await mediator.Send(ToCommand(req), ct);
        return created.IsSuccess
            ? CreatedAtAction(nameof(Get), new { id = created.Value.Id }, created.Value)
            : CreateRefusal(created.Error);
    }

    private static CreateTaskCommand ToCommand(CreateTaskRequest req)
    {
        var priority = Enum.TryParse<TaskPriority>(req.Priority, ignoreCase: true, out var p) ? p : TaskPriority.Normal;
        PhaseName? phaseName = string.IsNullOrEmpty(req.PhaseName) ? null : new PhaseName(req.PhaseName);
        return new CreateTaskCommand(req.Description, req.Repo, req.LoopRef, req.LoopParams?.GetRawText(), req.Title, req.RepoUrl,
            priority, req.ProjectId, req.GoalId, req.CreatedBy ?? "human", req.GithubIssueNumber, req.DependsOn,
            Hold: req.Hold, PhaseName: phaseName, Ordering: req.Ordering);
    }

    // A full queue is the one refusal that is the server's state, not the caller's input.
    private IActionResult CreateRefusal(CreateTaskFailure failure) => failure.Kind switch
    {
        CreateTaskFailureKind.QueueFull => StatusCode(StatusCodes.Status429TooManyRequests, failure.Detail),
        CreateTaskFailureKind.IssueAlreadyPlanned => Conflict(failure.Detail),
        _ => BadRequest(failure.Detail),
    };

    [HttpDelete("{id:guid}")]
    public async Task<IActionResult> Cancel(Guid id, CancellationToken ct)
    {
        var cancelled = await mediator.Send(new CancelTaskCommand(id), ct);
        if (cancelled.IsSuccess)
            return Ok(cancelled.Value);
        return cancelled.Error.Kind == CancelTaskFailureKind.NotFound ? NotFound() : BadRequest(cancelled.Error.Detail);
    }

    [HttpPost("{id:guid}/requeue")]
    public async Task<IActionResult> Requeue(
        Guid id, [FromBody(EmptyBodyBehavior = EmptyBodyBehavior.Allow)] RequeueTaskRequest? req, CancellationToken ct) =>
        RequeueResult(id, await mediator.Send(new RequeueTaskCommand(id, req?.StartFrom ?? RerunStart.Main), ct));

    // A refused requeue is a conflict, never a fake 204: a task outside the re-runnable set
    // (e.g. Completed), or a Trigger firing's task, which only its Trigger re-runs.
    private IActionResult RequeueResult(Guid id, TaskRequeueOutcome outcome) => outcome switch
    {
        TaskRequeueOutcome.Requeued => NoContent(),
        TaskRequeueOutcome.NotRerunnable => Conflict($"task {id} is not in a re-runnable state"),
        TaskRequeueOutcome.OwnedByTriggerFiring => Conflict(TriggerFiringTaskRerunException.MessageFor(id)),
        _ => throw new ArgumentOutOfRangeException(nameof(outcome), outcome, null),
    };

    [HttpPatch("{id:guid}")]
    public async Task<IActionResult> Update(Guid id, [FromBody] UpdateTaskRequest req, CancellationToken ct)
    {
        try
        {
            await mediator.Send(new UpdateTaskCommand(id, req.Title, req.Description), ct);
            return NoContent();
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpPatch("{id:guid}/project")]
    public async Task<IActionResult> AssignProject(Guid id, [FromBody] AssignProjectRequest req, CancellationToken ct)
    {
        try
        {
            await projectAssignment.AssignProjectAsync(id, req.ProjectId, ct);
            return NoContent();
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpPost("{id:guid}/retry-from-escalation")]
    public async Task<IActionResult> RetryFromEscalation(Guid id, CancellationToken ct)
    {
        try
        {
            var retried = await mediator.Send(new RetryFromEscalationCommand(id), ct);
            return retried.IsSuccess ? Ok(new { newRunId = retried.Value.NewRunId }) : RetryRefusal(retried.Error);
        }
        catch (RewindTaskNotOwnedException ex) { return Conflict(ex.Message); }
    }

    private IActionResult RetryRefusal(RetryFromEscalationFailure failure) => failure.Kind switch
    {
        RetryFromEscalationFailureKind.TaskNotFound => NotFound(failure.Detail),
        RetryFromEscalationFailureKind.OwnedByTriggerFiring => Conflict(failure.Detail),
        _ => BadRequest(failure.Detail),
    };

    [HttpPost("cancel-queued")]
    public async Task<IActionResult> CancelAllQueued(CancellationToken ct)
    {
        var count = await mediator.Send(new BulkCancelTasksCommand(FactoryTaskStatus.Queued), ct);
        return count.IsSuccess ? Ok(new { cancelled = count.Value }) : BadRequest(count.Error);
    }
}

public record AssignProjectRequest(Guid? ProjectId);

public record RequeueTaskRequest(RerunStart StartFrom = RerunStart.Main);

public record UpdateTaskRequest(string? Title = null, string? Description = null);

// LoopParams is a JSON object, kept as a JsonElement so its exact text reaches tasks.loop_params_json.
public record CreateTaskRequest(
    string Description,
    string Repo,
    string LoopRef,
    JsonElement? LoopParams = null,
    string? Title = null,
    string? RepoUrl = null,
    string? Priority = null,
    Guid? ProjectId = null,
    Guid? GoalId = null,
    string? CreatedBy = null,
    int? GithubIssueNumber = null,
    List<Guid>? DependsOn = null,
    bool Hold = false,
    string? PhaseName = null,
    TaskOrdering Ordering = TaskOrdering.Independent);
