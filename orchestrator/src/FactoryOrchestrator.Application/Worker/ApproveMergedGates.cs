using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>
/// The 60-second backstop for a human gate whose PR was merged: a merge webhook GitHub never
/// redelivers must not strand a run in waiting_gate. Merging the PR approves the merge, and nothing
/// the run asks after it.
/// </summary>
public sealed class ApproveMergedGatesHandler(
    IRunRepository runs, IPrMergeProbe merges, IRunControl control, ILogger<ApproveMergedGatesHandler> log)
{
    public const string Approver = "pr-merge-monitor";

    public async Task<int> HandleAsync(CancellationToken ct)
    {
        var approved = 0;
        foreach (var run in await runs.ListByStatusAsync(RunStatus.WaitingGate, ct))
            approved += await ApproveIfMergedAsync(run, ct) ? 1 : 0;
        return approved;
    }

    // One run's unreachable code host must not cost the runs after it their check this cycle:
    // it is logged with the run and asked again on the next tick.
    private async Task<bool> ApproveIfMergedAsync(Run run, CancellationToken ct)
    {
        if (!PullRequestRef.TryParse(run.PrUrl, out var pr))
            return false;
        try
        {
            return await runs.MergeAnswersGateAsync(run.Id, ct)
                && await merges.IsMergedAsync(pr.Repo, pr.Number, ct) && await ResumeAsync(run, ct);
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            log.LogWarning(ex, "Could not check whether PR {PrUrl} of run {RunId} is merged; retrying next cycle", run.PrUrl, run.Id);
            return false;
        }
    }

    private async Task<bool> ResumeAsync(Run run, CancellationToken ct)
    {
        var resumed = await control.ResumeGateAsync(run.Id, new GateVerdict(true, "pull request merged", Approver), ct);
        if (resumed.IsFailure)
            log.LogInformation("Run {RunId} merged PR needs no approval: {Detail}", run.Id, resumed.Error.Detail);
        return resumed.IsSuccess;
    }
}
