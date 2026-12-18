using FactoryOrchestrator.Application.Runs;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// Shared HTTP status translation for SubmitRunError across Runs, GitHub, and Jira endpoints.
/// </summary>
public static class SubmitRunErrorHttpMapper
{
    public static ObjectResult ToActionResult(SubmitRunFailure failure) => failure.Kind switch
    {
        SubmitRunError.ProjectNotFound => Problem(StatusCodes.Status404NotFound, "project not found"),
        SubmitRunError.TaskNotFound => Problem(StatusCodes.Status404NotFound, "task not found"),
        SubmitRunError.TaskProjectMismatch => Problem(StatusCodes.Status400BadRequest, "task does not belong to project"),
        SubmitRunError.PinNotFound => Problem(StatusCodes.Status404NotFound, failure.Detail ?? "loop not found"),
        SubmitRunError.PinUnresolved => Problem(StatusCodes.Status422UnprocessableEntity, failure.Detail ?? "loop did not resolve to a pin"),
        SubmitRunError.PinStoreUnavailable => Problem(StatusCodes.Status503ServiceUnavailable, failure.Detail ?? "pin store unavailable"),
        SubmitRunError.LoopHasNoPublishedVersion => Problem(StatusCodes.Status422UnprocessableEntity, failure.Detail ?? "loop has no published version"),
        SubmitRunError.EngineNotChosen => Problem(StatusCodes.Status422UnprocessableEntity, failure.Detail ?? "no engine chosen"),
        SubmitRunError.PlacementInvalid => Problem(StatusCodes.Status422UnprocessableEntity, failure.Detail ?? "invalid sandbox mode or engine"),
        SubmitRunError.TaskOwnedByScheduler => Problem(StatusCodes.Status409Conflict, "task is Queued: the scheduler starts it"),
        SubmitRunError.TaskStatusChanged => Problem(StatusCodes.Status409Conflict, "task changed status while the submission was prepared; retry"),
        SubmitRunError.TaskOwnedByTriggerFiring => Problem(StatusCodes.Status409Conflict, "task is a Trigger firing's run and cannot be re-run by hand; re-fire the Trigger instead"),
        SubmitRunError.TaskAlreadyRunning => Problem(StatusCodes.Status409Conflict, "task is already Running under another run; wait for that run to finish or cancel it"),
        _ => Problem(StatusCodes.Status400BadRequest, failure.Detail ?? "invalid submission"),
    };

    private static ObjectResult Problem(int status, string detail) =>
        new(new { detail }) { StatusCode = status };
}
