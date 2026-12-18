using System.Collections.Concurrent;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Process-local set of container names currently owned by a live session -- interactive
/// terminal WebSocket or pooled conversation pi process. Singleton -- one instance per
/// orchestrator process, matching the "liveness is per-process" contract documented on
/// <see cref="IActiveAgentContainerRegistry"/>.
/// </summary>
public sealed class ActiveAgentContainerRegistry : IActiveAgentContainerRegistry
{
    private readonly ConcurrentDictionary<string, byte> _live = new();

    public void Claim(string containerName) => _live[containerName] = 0;
    public void Release(string containerName) => _live.TryRemove(containerName, out _);
    public bool IsLive(string containerName) => _live.ContainsKey(containerName);
}
