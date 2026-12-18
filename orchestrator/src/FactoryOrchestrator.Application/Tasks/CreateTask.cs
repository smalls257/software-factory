using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Application.Tasks;

// Each refusal is an expected outcome of user input or load, so the caller maps it to a
// response instead of catching an exception it had to read the handler to know about.
public enum CreateTaskFailureKind { InvalidLoopRef, InvalidLoopParams, QueueFull, UnknownRepo, IssueAlreadyPlanned, DeadDependency }

public sealed record CreateTaskFailure(CreateTaskFailureKind Kind, string Detail);

/// <param name="LoopRef">Exact "name@version" of the Loop the task runs; its pin is cut when the run starts.</param>
/// <param name="LoopParamsJson">The Loop's parameter bindings as a JSON object; null when it takes none.</param>
public record CreateTaskCommand(
    string Description,
    string Repo,
    string LoopRef,
    string? LoopParamsJson = null,
    string? Title = null,
    string? RepoUrl = null,
    TaskPriority Priority = TaskPriority.Normal,
    Guid? ProjectId = null,
    Guid? GoalId = null,
    string CreatedBy = "human",
    int? GithubIssueNumber = null,
    IReadOnlyList<Guid>? DependsOn = null,
    string? SourceBranch = null,
    bool Hold = false,
    PhaseName? PhaseName = null,
    TaskOrdering Ordering = TaskOrdering.Independent) : ICommand<Result<FactoryTask, CreateTaskFailure>>;

public sealed class CreateTaskHandler(
    ITaskRepository tasks,
    ITaskQueueQuery queueQuery,
    IOptions<SchedulerOptions> schedulerOpts,
    IProjectRepository projects) : ICommandHandler<CreateTaskCommand, Result<FactoryTask, CreateTaskFailure>>
{
    public async ValueTask<Result<FactoryTask, CreateTaskFailure>> Handle(CreateTaskCommand cmd, CancellationToken ct)
    {
        var binding = TaskLoopBinding.Validate(cmd.LoopRef, cmd.LoopParamsJson);
        if (binding.IsFailure) return binding.Error;
        var capacity = await CheckQueueCapacityAsync(cmd, ct);
        if (capacity.IsFailure) return capacity.Error;
        var repoUrl = await ResolveRepoUrlAsync(cmd, ct);
        if (repoUrl.IsFailure) return repoUrl.Error;

        var dependencies = await CheckDependenciesCanFinishAsync(cmd.DependsOn ?? [], ct);
        if (dependencies.IsFailure) return dependencies.Error;

        var planned = await tasks.PlanAsync(NewTask(cmd, repoUrl.Value), cmd.DependsOn ?? [], cmd.Ordering, ct);
        return planned.MapError(existing => new CreateTaskFailure(CreateTaskFailureKind.IssueAlreadyPlanned,
            $"{cmd.Repo}#{cmd.GithubIssueNumber} already has an open task: {existing}. An issue gets one task at a time."));
    }

    private async Task<UnitResult<CreateTaskFailure>> CheckQueueCapacityAsync(CreateTaskCommand cmd, CancellationToken ct)
    {
        if (cmd.Hold)
            return UnitResult.Success<CreateTaskFailure>();
        var queued = await queueQuery.GetQueuedCountAsync(ct);
        var max = schedulerOpts.Value.MaxQueueDepth;
        return queued < max
            ? UnitResult.Success<CreateTaskFailure>()
            : UnitResult.Failure(new CreateTaskFailure(CreateTaskFailureKind.QueueFull, $"Queue is full ({queued}/{max})"));
    }

    // Dependents wait until each dependency completes. One that was cancelled, failed or never
    // existed cannot, so the new task would sit in the queue for good with nothing to explain it.
    private async Task<UnitResult<CreateTaskFailure>> CheckDependenciesCanFinishAsync(IReadOnlyList<Guid> dependsOn, CancellationToken ct)
    {
        foreach (var id in dependsOn)
        {
            var dependency = await tasks.GetByIdAsync(id, ct);
            if (dependency.HasValue && dependency.Value.Status is not (FactoryTaskStatus.Cancelled or FactoryTaskStatus.Failed)) continue;
            var state = dependency.HasValue ? $"is {dependency.Value.Status}" : "does not exist";
            return UnitResult.Failure(new CreateTaskFailure(CreateTaskFailureKind.DeadDependency,
                $"Cannot depend on task {id}: it {state}, so this task would never start."));
        }
        return UnitResult.Success<CreateTaskFailure>();
    }

    // Agents only know the repo slug (owner/name); the clone URL lives on the project. An unknown
    // repo on a project-scoped task is a loud failure -- a silently null RepoUrl downstream
    // produces an empty workspace and confusing run errors.
    private async Task<Result<string?, CreateTaskFailure>> ResolveRepoUrlAsync(CreateTaskCommand cmd, CancellationToken ct)
    {
        if (!string.IsNullOrEmpty(cmd.RepoUrl) || cmd.ProjectId is not Guid projectId)
            return cmd.RepoUrl;
        var project = await projects.GetByIdAsync(projectId, ct);
        var repoUrl = project.HasValue
            ? project.Value.Repos.FirstOrDefault(r => string.Equals(r.Repo, cmd.Repo, StringComparison.OrdinalIgnoreCase))?.RepoUrl
            : null;
        return string.IsNullOrEmpty(repoUrl)
            ? new CreateTaskFailure(CreateTaskFailureKind.UnknownRepo, $"Repo '{cmd.Repo}' is not registered on project {projectId}")
            : repoUrl;
    }

    private static FactoryTask NewTask(CreateTaskCommand cmd, string? repoUrl) => new()
    {
        Title = cmd.Title ?? TaskTitle.FromDescription(cmd.Description),
        Description = cmd.Description,
        Repo = cmd.Repo,
        RepoUrl = repoUrl,
        LoopRef = cmd.LoopRef,
        LoopParamsJson = cmd.LoopParamsJson,
        Priority = cmd.Priority,
        ProjectId = cmd.ProjectId,
        GoalId = cmd.GoalId,
        CreatedBy = cmd.CreatedBy,
        GithubIssueNumber = cmd.GithubIssueNumber,
        SourceBranch = cmd.SourceBranch,
        PhaseName = cmd.PhaseName,
        // A Hold task is not offered to the scheduler: a human must queue it.
        Status = cmd.Hold ? FactoryTaskStatus.Hold : FactoryTaskStatus.Queued,
    };
}
