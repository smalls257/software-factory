using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Application.Attachments;

/// A triggered run is a SubmitRun call — same validation, pin cut and default execution
/// path as a manual run — so the two cannot drift apart.
///
/// Idempotent per firing: the run's task takes the firing's id, and the run an id derived from
/// the firing (SubmissionIdentity). Every attempt — the first, a sweep retry, one racing a
/// late, abandoned success — first looks for the firing's run, then submits under those ids.
/// SubmitRun writes or resumes that one task; a repeat start finds the run row and answers
/// with the same run id, so a retry recovers without a second run.
public sealed class TriggeredRunSubmitter(
    ITriggerRepository triggers, ITriggerFiringRepository firings, IProjectRepository projects,
    ITaskRunLookup taskRuns, SubmitRunHandler submitRun)
    : ITriggeredRunSubmitter
{
    public async Task<TriggeredRunSubmission> SubmitAsync(Guid triggerId, Guid firingId, CancellationToken ct)
    {
        var trigger = await triggers.GetAsync(triggerId, ct);
        var firing = await firings.GetAsync(firingId, ct);
        if (trigger.HasNoValue || firing.HasNoValue)
            return TriggeredRunSubmission.Failed($"trigger {triggerId} or firing {firingId} no longer exists");
        var project = await projects.GetByIdAsync(trigger.Value.ProjectId, ct);
        if (project.HasNoValue)
            return TriggeredRunSubmission.Failed($"project {trigger.Value.ProjectId} no longer exists");
        if (await FindRunAsync(firingId, ct) is Guid existing)
            return TriggeredRunSubmission.Started(existing);
        return await SubmitFiringAsync(project.Value.Name, trigger.Value, firing.Value, ct);
    }

    // The earliest run under the firing's task: there is only ever one, but a lookup must not
    // pick a different run on a later call should that ever stop being true.
    public async Task<Guid?> FindRunAsync(Guid firingId, CancellationToken ct) =>
        (await taskRuns.ListAsync(TaskIdOf(firingId), ct)).MinBy(r => r.StartedAt)?.Id;

    private static Guid TaskIdOf(Guid firingId) => firingId;

    // Derived, not the firing id itself, so a run id never aliases a task or firing id.
    private static Guid RunIdOf(Guid firingId) =>
        new(SHA256.HashData(Encoding.UTF8.GetBytes($"trigger-firing-run:{firingId}"))[..16]);

    // SubmitRun owns the firing's task end to end -- writes it Running under the firing's id,
    // resumes it on a repeat, releases it if no run starts -- so nothing here releases it.
    private async Task<TriggeredRunSubmission> SubmitFiringAsync(string projectName, Trigger trigger, TriggerFiring firing, CancellationToken ct)
    {
        var identity = new SubmissionIdentity(TaskIdOf(firing.Id), RunIdOf(firing.Id), TriggerFiringId: firing.Id);
        var result = await submitRun.HandleAsync(BuildRequest(projectName, trigger, firing), identity, ct);
        if (result.IsSuccess)
            return TriggeredRunSubmission.Started(result.Value.RunId);
        // A pin store outage says nothing about the firing: left unconfirmed, the sweep retries it
        // (as when the throw reached the engine) instead of failing the firing for good.
        return result.Error.Kind == SubmitRunError.PinStoreUnavailable
            ? TriggeredRunSubmission.Unconfirmed($"submit_run: {result.Error}")
            : TriggeredRunSubmission.Failed($"submit_run: {result.Error}");
    }

    private static SubmitRunRequest BuildRequest(string projectName, Trigger trigger, TriggerFiring firing) => new(
        Project: projectName, TaskId: null, Task: Describe(trigger, firing), Repo: trigger.Repo,
        Loop: trigger.LoopRef, Params: TriggerBindings.Resolve(trigger.Bindings, firing.EventPayload));

    // The description's first line is the run's title wherever runs are listed. When the event
    // names the work (an issue's title), that leads, so people find the run by what it is doing
    // rather than by a firing id; the provenance line follows so the agents still see every field.
    private static string Describe(Trigger trigger, TriggerFiring firing)
    {
        var fields = string.Join(", ", firing.EventPayload.Select(kv => $"{kv.Key}={kv.Value}"));
        var provenance = $"Trigger '{trigger.Name}' firing {firing.Id} ({firing.Source}){(fields.Length > 0 ? $": {fields}" : "")}";
        return firing.EventPayload.TryGetValue(WorkTitleField, out var title) && !string.IsNullOrWhiteSpace(title)
            ? $"{title.Trim()}\n\n{provenance}"
            : provenance;
    }

    private const string WorkTitleField = "issue_title";
}
