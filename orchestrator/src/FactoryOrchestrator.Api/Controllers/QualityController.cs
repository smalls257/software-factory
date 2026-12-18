using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/quality")]
public class QualityController(IQualityRepository quality) : ControllerBase
{
    [HttpGet("project/{projectId}")]
    public async Task<IActionResult> ByProject(
        Guid projectId, [FromQuery] int limit = 20, CancellationToken ct = default)
    {
        var snapshots = await quality.ListByProjectAsync(projectId, limit, ct);
        return Ok(snapshots);
    }

    [HttpGet("repo/{*repo}")]
    public async Task<IActionResult> ByRepo(
        string repo, [FromQuery] int limit = 20, CancellationToken ct = default)
    {
        var snapshots = await quality.ListByRepoAsync(repo, limit, ct);
        return Ok(snapshots);
    }
}
