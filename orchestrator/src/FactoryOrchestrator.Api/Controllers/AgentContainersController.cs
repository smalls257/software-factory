using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// Admin endpoints for monitoring and killing agent Docker containers.
/// GET  /api/agent-containers          -- list running agent containers
/// DELETE /api/agent-containers/{name} -- force-kill a container this stack launched (404 for any other)
/// POST /api/agent-containers/cleanup  -- kill all factory agent containers
/// GET  /api/agent-containers/settings -- get current cap setting (persisted in factory_settings)
/// PUT  /api/agent-containers/settings -- update and persist the cap across restarts
/// </summary>
[ApiController]
[Route("api/agent-containers")]
public class AgentContainersController(
    ITerminalSessionFactory sessionFactory,
    IOptions<PiConversationOptions> options,
    IFactorySettingsRepository? settings = null,
    ILogger<AgentContainersController>? logger = null) : ControllerBase
{
    public const string MaxConcurrentKey = "containers.max_concurrent";
    private readonly PiConversationOptions _opts = options.Value;

    [HttpGet]
    public async Task<IActionResult> List(CancellationToken ct = default)
    {
        logger?.LogInformation("GET /api/agent-containers");
        await ResolveMaxConcurrentAsync(ct);
        return Ok(sessionFactory.ListAgentContainers());
    }

    [HttpDelete("{name}")]
    public IActionResult Kill(string name)
    {
        logger?.LogInformation("DELETE /api/agent-containers/{ContainerName}", name);
        return sessionFactory.KillAgentContainer(name) switch
        {
            AgentContainerKillResult.Removed => Ok(new { killed = name }),
            AgentContainerKillResult.NotOwned => NotFound(new { error = "No factory agent container has that name." }),
            _ => StatusCode(StatusCodes.Status503ServiceUnavailable, new { error = "Docker is unavailable." }),
        };
    }

    [HttpPost("cleanup")]
    public IActionResult Cleanup()
    {
        logger?.LogInformation("POST /api/agent-containers/cleanup");
        var containers = sessionFactory.ListAgentContainers().ToList();
        foreach (var c in containers)
            sessionFactory.KillAgentContainer(c.Id);
        return Ok(new { killed = containers.Count, containers = containers.Select(c => c.Name) });
    }

    [HttpGet("settings")]
    public async Task<IActionResult> GetSettings(CancellationToken ct = default)
    {
        logger?.LogInformation("GET /api/agent-containers/settings");
        var cap = await ResolveMaxConcurrentAsync(ct);
        return Ok(new { max_concurrent_agent_containers = cap });
    }

    [HttpPut("settings")]
    public async Task<IActionResult> UpdateSettings(
        [FromBody] AgentContainerSettings body, CancellationToken ct = default)
    {
        if (body.MaxConcurrentAgentContainers < 0)
            return BadRequest("Value must be >= 0 (0 = no cap).");
        _opts.MaxConcurrentAgentContainers = body.MaxConcurrentAgentContainers;
        if (settings is not null)
            await settings.SetAsync(MaxConcurrentKey, body.MaxConcurrentAgentContainers.ToString(), ct);
        logger?.LogInformation(
            "Updated agent container concurrency cap to {MaxConcurrentAgentContainers}",
            body.MaxConcurrentAgentContainers);
        return Ok(new { max_concurrent_agent_containers = _opts.MaxConcurrentAgentContainers });
    }

    private async Task<int> ResolveMaxConcurrentAsync(CancellationToken ct)
    {
        if (settings is null) return _opts.MaxConcurrentAgentContainers;
        var raw = await settings.GetAsync(MaxConcurrentKey, ct);
        if (!int.TryParse(raw, out var persisted) || persisted < 0)
            return _opts.MaxConcurrentAgentContainers;
        _opts.MaxConcurrentAgentContainers = persisted;
        return persisted;
    }
}

public record AgentContainerSettings(int MaxConcurrentAgentContainers);
