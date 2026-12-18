namespace FactoryOrchestrator.Core.Attachments;

// Every event that reaches a Trigger ends in exactly one of these. The set exists so that
// no event can leave the system without a row saying why — the legacy serialize policy
// dropped mid-run events with no trace.
public enum FiringOutcome
{
    Pending,
    AwaitingApproval,
    Started,
    Coalesced,
    Superseded,
    SkippedPaused,
    SkippedUntrustedAuthor,
    RejectedPayload,
    RejectedByApprover,
    DispatchFailed,
}

public sealed record TriggerFiring(
    Guid Id,
    Guid TriggerId,
    DateTime ReceivedAt,
    string Source,
    string DedupeKey,
    IReadOnlyDictionary<string, string> EventPayload,
    FiringOutcome Outcome,
    string? OutcomeDetail,
    Guid? SupersededBy,
    Guid? RunId,
    DateTime? DecidedAt);

public sealed record NewFiring(
    Guid Id,
    Guid TriggerId,
    string Source,
    string DedupeKey,
    IReadOnlyDictionary<string, string> EventPayload,
    FiringOutcome Outcome,
    string? OutcomeDetail);

public sealed record FiringOutcomeRecord(Guid FiringId, FiringOutcome Outcome, string? Detail, Guid? SupersededBy, Guid? RunId);

public enum FiringInsert { Inserted, Duplicate }
