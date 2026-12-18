using System.Net.WebSockets;

namespace FactoryOrchestrator.Core.Interfaces;

public sealed record LocalRuntimeHealth(
    bool BridgeReachable,
    bool CliInstalled,
    string? Version,
    string BridgeUrl);

/// <summary>
/// Port to the developer's host-local CLI runtime bridge for health probes and interactive PTY relay.
/// </summary>
public interface ILocalRuntimeBridge
{
    Task<LocalRuntimeHealth> GetHealthAsync(CancellationToken ct = default);
    Task RelayPtyAsync(WebSocket browserSocket, int cols, int rows, CancellationToken ct = default);
}
