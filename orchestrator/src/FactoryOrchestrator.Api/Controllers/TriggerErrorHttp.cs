using FactoryOrchestrator.Core.Attachments;
using Microsoft.AspNetCore.Http;

namespace FactoryOrchestrator.Api.Controllers;

public static class TriggerErrorHttp
{
    // No default arm on purpose: TriggerErrorHttpTests walks every member.
    public static int StatusFor(TriggerError error) => error switch
    {
        TriggerError.ProjectNotFound => StatusCodes.Status404NotFound,
        TriggerError.TriggerNotFound => StatusCodes.Status404NotFound,
        TriggerError.FiringNotFound => StatusCodes.Status404NotFound,
        TriggerError.NameTaken => StatusCodes.Status409Conflict,
        TriggerError.LoopRefNotExact => StatusCodes.Status422UnprocessableEntity,
        TriggerError.LoopVersionNotFound => StatusCodes.Status422UnprocessableEntity,
        TriggerError.LoopVersionUnsupported => StatusCodes.Status422UnprocessableEntity,
        TriggerError.RepoNotRegistered => StatusCodes.Status422UnprocessableEntity,
        TriggerError.BindingInvalid => StatusCodes.Status422UnprocessableEntity,
        TriggerError.MissingEventField => StatusCodes.Status422UnprocessableEntity,
        TriggerError.NotAwaitingApproval => StatusCodes.Status409Conflict,
        TriggerError.TriggerBusy => StatusCodes.Status409Conflict,
        TriggerError.DuplicateFiring => StatusCodes.Status409Conflict,
        TriggerError.SchedulingUnavailable => StatusCodes.Status503ServiceUnavailable,
        TriggerError.ConcurrentModification => StatusCodes.Status409Conflict,
        TriggerError.RenameNotSupported => StatusCodes.Status422UnprocessableEntity,
    };
}
