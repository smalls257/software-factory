using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Projects;

public record AddRepoCommand(
    Guid ProjectId,
    string Repo,
    string? RepoUrl = null,
    string? TechStack = null,
    string? Conventions = null) : ICommand;

public sealed class AddRepoHandler(IProjectRepository projects) : ICommandHandler<AddRepoCommand>
{
    public async ValueTask<Unit> Handle(AddRepoCommand cmd, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(cmd.ProjectId, ct);
        if (projectMaybe.HasNoValue)
            throw new KeyNotFoundException($"Project {cmd.ProjectId} not found");

        // Derive an HTTPS clone URL when the caller omits or blanks RepoUrl —
        // project_repos rows with a NULL repo_url silently skip sandbox provisioning
        // downstream and the pipeline crashes with NoneType when subprocess.run gets
        // a None container_id. Make the failure visible at insert time instead.
        var repoUrl = !string.IsNullOrWhiteSpace(cmd.RepoUrl)
            ? cmd.RepoUrl
            : RepoUrlResolver.DeriveFromSlug(cmd.Repo);

        await projects.AddRepoAsync(new ProjectRepo
        {
            ProjectId = cmd.ProjectId,
            Repo = cmd.Repo,
            RepoUrl = repoUrl,
            TechStack = cmd.TechStack,
            Conventions = cmd.Conventions,
        }, ct);

        return Unit.Value;
    }
}
