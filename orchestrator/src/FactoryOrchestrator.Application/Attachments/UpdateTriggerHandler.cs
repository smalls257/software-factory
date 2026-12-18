using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

/// A PATCH: every field is optional and an absent one keeps its stored value. Name is carried
/// only so a rename can be refused by name — a Trigger's name is its identity in the project.
public sealed record TriggerPatch
{
    public string? Name { get; init; }
    public string? LoopRef { get; init; }
    public string? Repo { get; init; }
    public IReadOnlyDictionary<string, TriggerBinding>? Bindings { get; init; }
    public FiringSpec? Firing { get; init; }
    public TriggerApproval? Approval { get; init; }
    public TriggerConcurrency? Concurrency { get; init; }

    public bool Renames(Trigger stored) => Name is not null && Name != stored.Name;

    // Name is never written, so a patch carrying only it (unchanged) changes nothing either.
    public bool ChangesNothing => LoopRef is null && Repo is null && Bindings is null && Firing is null
        && Approval is null && Concurrency is null;

    public TriggerDraft MergeOnto(Trigger stored) => new(stored.Name, LoopRef ?? stored.LoopRef, Repo ?? stored.Repo,
        Bindings ?? stored.Bindings, Firing ?? stored.Firing, Approval ?? stored.Approval, Concurrency ?? stored.Concurrency);
}

public sealed class UpdateTriggerHandler(ITriggerRepository triggers, ITriggerDraftValidator validator)
{
    // The merged draft is validated whole: a PATCH of loop_ref alone must still be checked
    // against the stored bindings, which the new version may no longer accept.
    public async Task<Result<Trigger, TriggerFailure>> HandleAsync(Guid triggerId, TriggerPatch patch, CancellationToken ct)
    {
        var existing = await triggers.GetAsync(triggerId, ct);
        if (existing.HasNoValue)
            return new TriggerFailure(TriggerError.TriggerNotFound, $"trigger {triggerId} not found");
        if (patch.Renames(existing.Value))
            return new TriggerFailure(TriggerError.RenameNotSupported, "rename not supported; delete and recreate");
        // 200 with the stored Trigger, not 422: an empty PATCH is a valid request for no change
        // (a client sending only its diff may have none). Writing it would only bump updated_at.
        if (patch.ChangesNothing)
            return existing.Value;
        var draft = patch.MergeOnto(existing.Value);
        var valid = await validator.ValidateAsync(existing.Value.ProjectId, draft, ct);
        if (valid.IsFailure)
            return valid.Error;
        var written = await triggers.UpdateAsync(existing.Value, Apply(existing.Value, draft), ct);
        return await ReadBackAsync(triggerId, written, ct);
    }

    private static Trigger Apply(Trigger stored, TriggerDraft draft) => stored with
    {
        LoopRef = draft.LoopRef, Repo = draft.Repo, Bindings = draft.Bindings, Firing = draft.Firing,
        Approval = draft.Approval, Concurrency = draft.Concurrency, UpdatedAt = DateTime.UtcNow,
    };

    // UpdateAsync writes configuration only, so the stored row — not the copy built from the
    // earlier read — is what the caller must see: a pause or delete may have landed meanwhile.
    // Not written and still there means another PATCH changed the configuration first; this
    // one, built from the older read, would have reverted it.
    private async Task<Result<Trigger, TriggerFailure>> ReadBackAsync(Guid triggerId, bool written, CancellationToken ct)
    {
        var stored = await triggers.GetAsync(triggerId, ct);
        if (stored.HasNoValue)
            return new TriggerFailure(TriggerError.TriggerNotFound, $"trigger {triggerId} was deleted during the update");
        if (!written)
            return new TriggerFailure(TriggerError.ConcurrentModification, $"trigger {triggerId} was changed by another update since it was read; re-read and retry");
        return stored.Value;
    }
}
