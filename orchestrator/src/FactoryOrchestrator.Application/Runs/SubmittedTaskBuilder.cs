using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Application.Runs;

/// Describes the task a run submission creates, and the claim token it is Running under.
/// Pure description: it writes nothing, so SubmittedRunTasks keeps the commit/release logic.
internal sealed class SubmittedTaskBuilder(IProjectRepository projects)
{
    // The same token on every repeat of one submission: that is how a repeat tells its own
    // task, Running under it, from a task some other run holds. Derived from the run id, and
    // hashed so it never aliases a run, task or firing id.
    public static Guid ClaimOf(SubmissionIdentity identity) =>
        new(SHA256.HashData(Encoding.UTF8.GetBytes($"submission-claim:{identity.RunId}"))[..16]);

    public async Task<FactoryTask> BuildAsync(
        SubmitRunRequest req, Guid projectId, SubmissionIdentity? identity, Guid submission, CancellationToken ct)
    {
        var task = DescribedTask(req, projectId);
        task.Id = identity?.TaskId ?? Guid.NewGuid();
        task.TriggerFiringId = identity?.TriggerFiringId;
        task.RepoUrl = await RegisteredRepoUrlAsync(projectId, req.Repo, ct);
        // Born Running, never inserted Queued then moved: see CommitAsync. Under the
        // submission's claim, as every write into Running is.
        task.Status = FactoryTaskStatus.Running;
        task.ClaimId = submission;
        return task;
    }

    // The loop ref and params ride on the task so a requeue of it runs the same loop.
    // Empty or null repo defaults to "observer/none" so observer runs satisfy NOT NULL on tasks.repo.
    private static FactoryTask DescribedTask(SubmitRunRequest req, Guid projectId) => new()
    {
        Title = TaskTitle.FromDescription(req.Task!),
        Description = req.Task!,
        Repo = string.IsNullOrWhiteSpace(req.Repo) ? "observer/none" : req.Repo.Trim(),
        ProjectId = projectId,
        LoopRef = req.Loop,
        LoopParamsJson = SerializeLoopParams(req),
        GithubIssueNumber = req.GithubIssueNumber,
        JiraIssueKey = req.JiraIssueKey,
        CreatedAt = DateTime.UtcNow,
        UpdatedAt = DateTime.UtcNow,
    };

    private static string? SerializeLoopParams(SubmitRunRequest req) =>
        req.EffectiveLoopParams() is { } loopParams ? JsonSerializer.Serialize(loopParams) : null;

    // Mirrors CreateTaskHandler's auto-resolution: agents only know the "owner/name"
    // slug, the clone URL lives on the project's registered repo. Left null (rather
    // than failing the submission) when the repo isn't registered -- SDK runs predate
    // AddRepo-based project setup in some flows, and a null RepoUrl surfaces later as
    // an empty workspace with an explicit repo name in the log, not a mystery.
    private async Task<string?> RegisteredRepoUrlAsync(Guid projectId, string? repo, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(repo) || string.Equals(repo.Trim(), "observer/none", StringComparison.OrdinalIgnoreCase))
            return null;
        var project = await projects.GetByIdAsync(projectId, ct);
        return project.HasValue
            ? project.Value.Repos.FirstOrDefault(r => string.Equals(r.Repo, repo, StringComparison.OrdinalIgnoreCase))?.RepoUrl
            : null;
    }
}
