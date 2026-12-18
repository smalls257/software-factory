using FactoryOrchestrator.Api.Security;
using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Application.Workers;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// Which secret NAMES each worker holds. The worker PUTs it as the machine principal; Studio (operator) may only read it.
/// Values never travel here: the report is validated to names, and nothing returns a value.
/// </summary>
[ApiController]
[Authorize(AuthenticationSchemes = ApiKeyAuthenticationOptions.Scheme)]
public sealed class WorkerReadinessController(
    ReportWorkerReadinessHandler report, ListWorkerReadinessHandler list,
    ILogger<WorkerReadinessController> logger) : ControllerBase
{
    [Authorize(Policy = CallerIdentityRegistration.MachineOnly)]
    [HttpPut("/api/worker/readiness")]
    public async Task<IActionResult> Report([FromBody] ReadinessBody body, CancellationToken ct)
    {
        logger.LogInformation("Worker readiness report from {WorkerId}", body.WorkerId);
        var request = new ReportWorkerReadinessRequest(body.WorkerId, body.SecretNames, body.Github?.Mode, body.Sources);
        var result = await report.HandleAsync(request, ct);
        return result.IsSuccess ? NoContent() : BadRequest(new { error = "invalid_request", detail = result.Error });
    }

    [HttpGet("/api/workers/readiness")]
    public async Task<IActionResult> List(CancellationToken ct)
    {
        var views = await list.HandleAsync(ct);
        return Ok(views.Select(v => new ReadinessResponse(
            v.Readiness.WorkerId, v.Readiness.SecretNames, v.Readiness.GitHubMode, v.Readiness.ReportedAt, v.Stale)));
    }
}

public sealed record ReadinessBody(
    [property: System.Text.Json.Serialization.JsonPropertyName("worker_id")] string? WorkerId,
    [property: System.Text.Json.Serialization.JsonPropertyName("secret_names")] IReadOnlyList<string>? SecretNames,
    ReadinessGitHub? Github,
    IReadOnlyList<string>? Sources);

public sealed record ReadinessGitHub(string? Mode);

public sealed record ReadinessResponse(
    string WorkerId, IReadOnlyList<string> SecretNames, string? GithubMode, DateTimeOffset ReportedAt, bool Stale);
