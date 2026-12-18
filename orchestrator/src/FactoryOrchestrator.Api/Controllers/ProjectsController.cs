using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/projects")]
public class ProjectsController(
    IMediator mediator,
    IActivityLogger activityLogger,
    GitHubService gitHub) : ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> List([FromQuery] string? status, CancellationToken ct)
    {
        ProjectStatus? parsed = Enum.TryParse<ProjectStatus>(status, ignoreCase: true, out var s) ? s : null;
        var result = await mediator.Send(new ListProjectsQuery(parsed), ct);
        return Ok(result);
    }

    [HttpGet("{id:guid}")]
    public async Task<IActionResult> Get(Guid id, CancellationToken ct)
    {
        var project = await mediator.Send(new GetProjectQuery(id), ct);
        return project is null ? NotFound() : Ok(project);
    }

    [HttpPost]
    public async Task<IActionResult> Create([FromBody] CreateProjectRequest req, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(req.Name)) return BadRequest("name is required");

        var project = await mediator.Send(
            new CreateProjectCommand(
                Name: req.Name,
                Description: req.Description ?? "",
                JiraProjectKey: string.IsNullOrWhiteSpace(req.JiraProjectKey) ? null : req.JiraProjectKey),
            ct);

        if (req.Repo is not null)
            return await CreateWithBootstrappedRepoAsync(project.Id, req.Repo, ct);

        return CreatedAtAction(nameof(Get), new { id = project.Id }, project);
    }

    private async Task<IActionResult> CreateWithBootstrappedRepoAsync(
        Guid projectId, RepoSpec repo, CancellationToken ct)
    {
        await BootstrapProjectRepoAsync(projectId, repo, ct);
        var enriched = await mediator.Send(new GetProjectQuery(projectId), ct);
        return CreatedAtAction(nameof(Get), new { id = projectId }, enriched);
    }

    private async Task BootstrapProjectRepoAsync(Guid projectId, RepoSpec repo, CancellationToken ct)
    {
        await mediator.Send(new AddRepoCommand(projectId, repo.Repo, repo.RepoUrl, repo.TechStack), ct);
    }

    [HttpPut("{id:guid}")]
    public async Task<IActionResult> Update(Guid id, [FromBody] UpdateProjectRequest req, CancellationToken ct)
    {
        try
        {
            await mediator.Send(new UpdateProjectCommand(id, req.Name, req.Description ?? ""), ct);
            return NoContent();
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpPut("{id:guid}/config")]
    public async Task<IActionResult> UpdateConfig(
        Guid id, [FromBody] UpdateProjectConfigRequest req, CancellationToken ct)
    {
        var result = await mediator.Send(
            new UpdateProjectConfigCommand(
                id, req.DefaultLoopRef, req.SlotOverrides, req.IntakeFilter, req.JiraProjectKey, req.DefaultEngine),
            ct);
        if (result.IsSuccess) return Ok(result.Value);
        return result.Error == UpdateProjectConfigError.ProjectNotFound
            ? NotFound()
            : BadRequest(new { detail = "intakeMode must be 'manual_queue' or 'auto_run'" });
    }

    [HttpDelete("{id:guid}")]
    public async Task<IActionResult> Delete(Guid id, CancellationToken ct)
    {
        var project = await mediator.Send(new GetProjectQuery(id), ct);
        if (project is null) return NotFound();
        await mediator.Send(new DeleteProjectCommand(id), ct);
        return NoContent();
    }

    [HttpPost("{id:guid}/repos")]
    public async Task<IActionResult> AddRepo(Guid id, [FromBody] AddRepoRequest req, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(req.Repo)) return BadRequest("repo is required");

        try
        {
            await mediator.Send(new AddRepoCommand(id, req.Repo, req.RepoUrl, req.TechStack, req.Conventions), ct);

            // Scaffold the Factory revision workflow into the repo (fire-and-forget)
            _ = Task.Run(async () =>
            {
                await gitHub.ScaffoldRevisionWorkflowAsync(req.Repo, CancellationToken.None);
            }, CancellationToken.None);

            return NoContent();
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpDelete("{id:guid}/repos/{*repo}")]
    public async Task<IActionResult> RemoveRepo(Guid id, string repo, CancellationToken ct)
    {
        try
        {
            await mediator.Send(new RemoveRepoCommand(id, Uri.UnescapeDataString(repo)), ct);
            return NoContent();
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpPost("{id:guid}/goals")]
    public async Task<IActionResult> AddGoal(Guid id, [FromBody] AddGoalRequest req, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(req.Description)) return BadRequest("description is required");

        try
        {
            var goal = await mediator.Send(new AddGoalCommand(id, req.Description), ct);
            return Created($"/api/projects/{id}", goal);
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpGet("{id:guid}/activity")]
    public async Task<IActionResult> GetActivity(Guid id, [FromQuery] int limit = 200, CancellationToken ct = default)
    {
        var entries = await activityLogger.ListAsync(id, limit, ct);
        return Ok(entries);
    }

    [HttpPut("{id:guid}/goals/{goalId:guid}")]
    public async Task<IActionResult> UpdateGoal(Guid id, Guid goalId, [FromBody] UpdateGoalRequest req, CancellationToken ct)
    {
        if (!Enum.TryParse<GoalStatus>(req.Status, ignoreCase: true, out var goalStatus))
            return BadRequest("Invalid status. Must be Active, Completed, or Abandoned.");

        try
        {
            await mediator.Send(new UpdateGoalCommand(id, goalId, goalStatus), ct);
            return NoContent();
        }
        catch (KeyNotFoundException) { return NotFound(); }
    }

    [HttpPost("{id:guid}/queue-tasks")]
    public async Task<IActionResult> QueueHeldTasks(Guid id, CancellationToken ct)
    {
        var queued = await mediator.Send(new QueueHeldTasksCommand(id), ct);
        return Ok(new { queued });
    }
}

// Request DTOs live in ProjectRequests.cs (same namespace, same assembly).
