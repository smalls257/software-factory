using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

public sealed record TriggerDraft(
    string Name,
    string LoopRef,
    string Repo,
    IReadOnlyDictionary<string, TriggerBinding> Bindings,
    FiringSpec Firing,
    TriggerApproval Approval,
    TriggerConcurrency Concurrency);

public interface ITriggerDraftValidator
{
    Task<UnitResult<TriggerFailure>> ValidateAsync(Guid projectId, TriggerDraft draft, CancellationToken ct);
}

/// Everything that can make a Trigger unfireable is checked here, at create/patch, while the
/// operator is present — not discovered by an unattended firing later.
public sealed class TriggerDraftValidator(IProjectRepository projects, ILoopRegistryClient registry) : ITriggerDraftValidator
{
    public async Task<UnitResult<TriggerFailure>> ValidateAsync(Guid projectId, TriggerDraft draft, CancellationToken ct)
    {
        if (!LoopBinding.TryParse(draft.LoopRef, out var loopRef))
            return Fail(TriggerError.LoopRefNotExact, $"'{draft.LoopRef}' is not name@version or name@latest");
        if (draft.Firing is FiringSpec.Cron cron && !CronScheduleMatcher.IsValid(cron.Schedule, cron.Timezone))
            return Fail(TriggerError.BindingInvalid, $"invalid cron schedule '{cron.Schedule}' or timezone '{cron.Timezone}'");
        var repoCheck = await CheckRepoAsync(projectId, draft, ct);
        if (repoCheck.IsFailure)
            return repoCheck;
        return await CheckBindingsAsync(loopRef, draft, ct);
    }

    private async Task<UnitResult<TriggerFailure>> CheckBindingsAsync(LoopBinding loopRef, TriggerDraft draft, CancellationToken ct)
    {
        // name@latest is checked against the newest version as of now: a later publish may
        // change the params, which surfaces as a failed firing, not here.
        try
        {
            var version = await registry.GetVersionAsync(loopRef.Name, loopRef.PinnedVersion, ct);
            if (version.HasNoValue)
                return Fail(TriggerError.LoopVersionNotFound, $"loop version {loopRef} is not published");
            return BindingValidator.Validate(version.Value.Params, draft.Bindings, draft.Firing);
        }
        catch (UnsupportedLoopVersionException unsupported)
        {
            return Fail(TriggerError.LoopVersionUnsupported, unsupported.Message);
        }
    }

    // An unregistered repo yields a null RepoUrl at submit and an empty workspace several
    // nodes later (followup #3) — refused here instead. Observer triggers (cron, alert_webhook,
    // manual, jira_transition) may omit a repo or pass "observer/none".
    private async Task<UnitResult<TriggerFailure>> CheckRepoAsync(Guid projectId, TriggerDraft draft, CancellationToken ct)
    {
        var project = await projects.GetByIdAsync(projectId, ct);
        if (project.HasNoValue)
            return Fail(TriggerError.ProjectNotFound, $"project {projectId} not found");
        if (IsObserverRepo(draft.Repo) && draft.Firing is FiringSpec.Cron or FiringSpec.AlertWebhook or FiringSpec.Manual or FiringSpec.JiraTransition)
            return UnitResult.Success<TriggerFailure>();
        var registered = project.Value.Repos.Any(r => string.Equals(r.Repo, draft.Repo, StringComparison.OrdinalIgnoreCase));
        return registered ? UnitResult.Success<TriggerFailure>() : Fail(TriggerError.RepoNotRegistered, $"repo '{draft.Repo}' is not registered on the project");
    }

    private static bool IsObserverRepo(string? repo) =>
        string.IsNullOrWhiteSpace(repo) || string.Equals(repo.Trim(), "observer/none", StringComparison.OrdinalIgnoreCase);

    private static UnitResult<TriggerFailure> Fail(TriggerError code, string detail) => UnitResult.Failure(new TriggerFailure(code, detail));
}
