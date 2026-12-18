namespace FactoryOrchestrator.Core.Models;

/// <summary>
/// Tuning for <c>AgentContainerStalenessSweeper</c>, the reclaim path for interactive PTY
/// session containers (factory.agent=true) that outlive their WebSocket -- socket drops
/// abnormally, browser tab closes, or the orchestrator restarts without draining sessions.
/// The worker sandbox sweep cannot see these; it filters on a different label.
/// </summary>
public class AgentContainerSweepOptions
{
    /// <summary>How often the sweep runs.</summary>
    public int SweepIntervalMinutes { get; set; } = 5;

    /// <summary>
    /// Minimum container age before an unclaimed container is considered orphaned rather than
    /// mid-handshake. Covers the window between `docker run` starting a container and the
    /// owning WebSocket registering itself as live -- without this, the sweeper could race a
    /// session that is actively being accepted and kill it out from under a fresh connection.
    /// </summary>
    public int GraceMinutes { get; set; } = 30;

    public TimeSpan SweepInterval => TimeSpan.FromMinutes(SweepIntervalMinutes);
    public TimeSpan Grace => TimeSpan.FromMinutes(GraceMinutes);
}
