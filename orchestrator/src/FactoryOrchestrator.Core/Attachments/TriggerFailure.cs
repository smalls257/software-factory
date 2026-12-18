namespace FactoryOrchestrator.Core.Attachments;

// Typed so the HTTP mapping is checked by a test over every member (TriggerErrorHttpTests);
// a string-keyed failure surfaces as an anonymous 500 instead of a mapped status.
public enum TriggerError
{
    ProjectNotFound,
    TriggerNotFound,
    FiringNotFound,
    NameTaken,
    LoopRefNotExact,
    LoopVersionNotFound,
    LoopVersionUnsupported,
    RepoNotRegistered,
    BindingInvalid,
    MissingEventField,
    NotAwaitingApproval,
    TriggerBusy,
    DuplicateFiring,
    SchedulingUnavailable,
    // A PATCH built from a read another writer's configuration change has since overtaken.
    ConcurrentModification,
    // A PATCH carrying a different name: a Trigger's name is its identity in the project.
    RenameNotSupported,
}

public sealed record TriggerFailure(TriggerError Code, string Detail);
