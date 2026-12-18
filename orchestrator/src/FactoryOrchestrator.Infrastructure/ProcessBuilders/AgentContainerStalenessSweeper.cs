using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Periodic background service that reclaims interactive PTY agent containers
/// (factory.agent=true) left behind when their owning WebSocket dies abnormally --
/// socket drop, closed browser tab, or an orchestrator restart mid-session. The worker
/// sandbox sweep (agent_workspace/docker.py) filters on a different label and structurally
/// cannot see these; this is their only reclaim path. It only ever sees containers carrying this
/// stack's owner label (ITerminalSessionFactory.StackLabel), because the live and browser-test
/// stacks share one daemon and each must leave the other's sessions alone.
///
/// Lives in Infrastructure (not Api) so the orphan-or-not decision stays out of the Api layer
/// per ORCH-API-R007 -- mirrors PiSessionReaper, which makes the same kind of call. Api's
/// Program.cs registers it as a hosted service, so it still runs inside the process that owns
/// the WebSockets and the session registry.
/// </summary>
public sealed class AgentContainerStalenessSweeper(
    ITerminalSessionFactory sessionFactory,
    IActiveAgentContainerRegistry liveSessions,
    IOptions<AgentContainerSweepOptions> options,
    ILogger<AgentContainerStalenessSweeper> logger) : BackgroundService
{
    private readonly AgentContainerSweepOptions _opts = options.Value;

    /// <summary>
    /// Exposed for unit tests to drive a sweep directly without a timer.
    /// Returns the number of containers reclaimed.
    /// </summary>
    public Task<int> TickAsync(CancellationToken ct)
    {
        var now = DateTimeOffset.UtcNow;
        var reclaimed = 0;

        foreach (var container in sessionFactory.ListAgentContainers())
        {
            if (liveSessions.IsLive(container.Name)) continue;
            if (!TryGetAge(container, now, out var age)) continue;
            if (age < _opts.Grace) continue; // could still be mid-accept; see IActiveAgentContainerRegistry docs

            if (TryReclaim(container, age)) reclaimed++;
        }

        return Task.FromResult(reclaimed);
    }

    // One bad row -- a docker daemon hiccup, a container removed out-of-band between list and
    // kill -- must not poison the rest of the batch; every other orphan in this tick still
    // needs reclaiming. Mirrors the same rule TryGetAge already applies to an unparseable date.
    private bool TryReclaim(AgentContainerInfo container, TimeSpan age)
    {
        try
        {
            sessionFactory.KillAgentContainer(container.Id);
            logger.LogWarning(
                "Reclaimed orphaned agent container {Name} (role={Role}, age={AgeMinutes}m): " +
                "no live session in this process claims it and it exceeded the {GraceMinutes}m grace window",
                container.Name, container.Role, (int)age.TotalMinutes, _opts.GraceMinutes);
            return true;
        }
        catch (Exception ex)
        {
            logger.LogError(ex,
                "Failed to reclaim agent container {Name} (role={Role}): continuing with remaining containers",
                container.Name, container.Role);
            return false;
        }
    }

    // Docker's `{{.CreatedAt}}` format varies across versions/locales; a container whose
    // timestamp TerminalSessionFactory could not parse must be spared -- killing on unknown
    // age risks destroying a live session, and the whole point of the sweep is to be safe to
    // leave broken rather than aggressive. Surface it loudly so the blind spot is visible.
    private bool TryGetAge(AgentContainerInfo container, DateTimeOffset now, out TimeSpan age)
    {
        if (container.CreatedAt is { } createdAt)
        {
            age = now - createdAt;
            return true;
        }

        logger.LogWarning(
            "Cannot age agent container {Name} (role={Role}): unparseable CreatedAt {RawCreatedAt} -- " +
            "sparing it this cycle instead of guessing",
            container.Name, container.Role, container.RawCreatedAt);
        age = default;
        return false;
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                var reclaimed = await TickAsync(stoppingToken);
                if (reclaimed > 0)
                    logger.LogInformation("Agent container sweep reclaimed {Count} orphaned container(s)", reclaimed);
            }
            catch (Exception ex) when (!ex.IsCancellationOf(stoppingToken))
            {
                logger.LogError(ex, "Agent container sweep tick failed; continuing");
            }
            try { await Task.Delay(_opts.SweepInterval, stoppingToken); }
            catch (OperationCanceledException) { break; }
        }
    }
}
