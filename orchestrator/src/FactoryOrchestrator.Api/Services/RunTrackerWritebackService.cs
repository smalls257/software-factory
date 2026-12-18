using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Writes Run terminal and gate-waiting outcomes back to linked GitHub issues and Jira tickets.
/// Logs loudly and raises an <see cref="AttentionItem"/> on external failures (Sensor: no silent fallback).
/// </summary>
public sealed class RunTrackerWritebackService(
    IRunRepository runs,
    ITaskRepository tasks,
    GitHubService github,
    IJiraClient? jira,
    IAttentionRepository attention,
    IConfiguration configuration,
    ILogger<RunTrackerWritebackService> logger,
    IFactorySettingsRepository? settings = null)
{
    public const string WritebackEnabledKey = "tracker.writeback_enabled";

    public async Task NotifyAsync(
        Guid runId,
        RunStatus status,
        string? prUrl = null,
        string? reason = null,
        CancellationToken ct = default)
    {
        if (status is not (RunStatus.Completed or RunStatus.Failed or RunStatus.WaitingGate))
            return;
        if (!await IsWritebackEnabledAsync(ct))
        {
            logger.LogInformation("Skipping tracker writeback for run {RunId} ({Status}): disabled in platform settings", runId, status);
            return;
        }
        if (await ResolveTargetAsync(runId, ct) is var (run, task))
            await DispatchTrackerUpdatesAsync(runId, run, task, status, prUrl, reason, ct);
    }

    private async Task DispatchTrackerUpdatesAsync(
        Guid runId, Run run, FactoryTask task, RunStatus status, string? prUrl, string? reason, CancellationToken ct)
    {
        var effectivePrUrl = string.IsNullOrWhiteSpace(prUrl) ? run.PrUrl : prUrl;
        var effectiveReason = string.IsNullOrWhiteSpace(reason) ? run.Error ?? run.TerminationReason : reason;
        var comment = FormatComment(runId, status, effectivePrUrl, effectiveReason);

        if (HasGitHubTarget(task))
            await WriteGitHubAsync(runId, task, task.GithubIssueNumber!.Value, status, comment, ct);

        if (!string.IsNullOrWhiteSpace(task.JiraIssueKey))
            await WriteJiraAsync(runId, task, task.JiraIssueKey, status, comment, effectivePrUrl, ct);
    }

    private async Task<bool> IsWritebackEnabledAsync(CancellationToken ct)
    {
        if (settings is null) return true;
        var raw = await settings.GetAsync(WritebackEnabledKey, ct);
        return !bool.TryParse(raw, out var enabled) || enabled;
    }

    private async Task<(Run Run, FactoryTask Task)?> ResolveTargetAsync(Guid runId, CancellationToken ct)
    {
        var runMaybe = await runs.GetByIdAsync(runId, ct);
        if (runMaybe.HasNoValue)
            return null;
        var taskMaybe = await tasks.GetByIdAsync(runMaybe.Value.TaskId, ct);
        if (taskMaybe.HasNoValue)
            return null;
        var task = taskMaybe.Value;
        return task.GithubIssueNumber is null && string.IsNullOrWhiteSpace(task.JiraIssueKey)
            ? null
            : (runMaybe.Value, task);
    }

    private static bool HasGitHubTarget(FactoryTask task) =>
        task.GithubIssueNumber is not null && !string.IsNullOrWhiteSpace(task.Repo) && task.Repo.Contains('/');

    private async Task WriteGitHubAsync(
        Guid runId, FactoryTask task, int issueNumber, RunStatus status, string comment, CancellationToken ct)
    {
        try
        {
            await github.PostIssueCommentAsync(task.Repo, issueNumber, comment, ct);
            if (status == RunStatus.Completed && ShouldCloseGitHubIssue(task))
                await github.UpdateIssueAsync(task.Repo, issueNumber, new UpdateIssueRequest(State: "closed"), ct);
        }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            logger.LogError(ex, "GitHub writeback failed for run {RunId} on {Repo}#{IssueNumber}", runId, task.Repo, issueNumber);
            await RecordFailureAttentionAsync(runId, task.Id, "github", $"{task.Repo}#{issueNumber}", status, ex);
        }
    }

    private async Task WriteJiraAsync(
        Guid runId, FactoryTask task, string jiraKey, RunStatus status, string comment, string? prUrl, CancellationToken ct)
    {
        if (jira is null)
        {
            logger.LogWarning("Skipping Jira writeback for run {RunId} ({JiraIssueKey}): Jira client is not enabled", runId, jiraKey);
            return;
        }
        try
        {
            await jira.AddCommentAsync(jiraKey, comment, ct);
            if (!string.IsNullOrWhiteSpace(prUrl))
                await jira.LinkPrAsync(jiraKey, prUrl, ct);
        }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            logger.LogError(ex, "Jira writeback failed for run {RunId} on {JiraIssueKey}", runId, jiraKey);
            await RecordFailureAttentionAsync(runId, task.Id, "jira", jiraKey, status, ex);
        }
    }

    private async Task RecordFailureAttentionAsync(
        Guid runId, Guid taskId, string tracker, string target, RunStatus status, Exception ex)
    {
        try
        {
            await attention.CreateAsync(new AttentionItem
            {
                Id = Guid.NewGuid(),
                RunId = runId,
                TaskId = taskId,
                Node = $"writeback:{tracker}",
                EventType = "tracker_writeback_failed",
                Message = $"Failed to write back {status} status to {tracker} ({target}): {ex.Message}",
                Metadata = JsonSerializer.Serialize(new { tracker, target, status = status.ToString(), error = ex.Message }),
                CreatedAt = DateTime.UtcNow,
            }, CancellationToken.None);
        }
        catch (Exception attentionEx)
        {
            logger.LogCritical(attentionEx,
                "Failed to persist tracker_writeback_failed AttentionItem for run {RunId} ({Tracker} {Target})",
                runId, tracker, target);
        }
    }

    private bool ShouldCloseGitHubIssue(FactoryTask task)
    {
        if (configuration.GetValue<bool>("GitHub:CloseIssueOnComplete"))
            return true;
        var parsed = LoopParamsJson.Parse(task.LoopParamsJson);
        if (parsed.IsSuccess && parsed.Value.TryGetValue("close_github_issue", out var val))
            return val is bool b && b || val is JsonElement { ValueKind: JsonValueKind.True };
        return false;
    }

    private string FormatComment(Guid runId, RunStatus status, string? prUrl, string? reason)
    {
        var baseUrl = (configuration["OrchestratorUrl"] ?? "").TrimEnd('/');
        var runLink = string.IsNullOrEmpty(baseUrl) ? $"/runs/{runId}" : $"{baseUrl}/runs/{runId}";
        var sb = new StringBuilder();
        sb.AppendLine($"Software Factory run `{runId}` transitioned to **{status}**.");
        if (!string.IsNullOrWhiteSpace(prUrl))
            sb.AppendLine($"PR: {prUrl}");
        if (!string.IsNullOrWhiteSpace(reason))
            sb.AppendLine($"Detail: {reason}");
        sb.Append($"Dashboard: {runLink}");
        return sb.ToString();
    }
}
