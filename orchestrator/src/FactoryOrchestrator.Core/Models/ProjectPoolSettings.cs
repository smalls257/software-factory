namespace FactoryOrchestrator.Core.Models;

/// <summary>
/// Per-project sizing for the long-lived pi process pool. Read on every
/// session acquisition so operators can retune without restarting the API.
/// </summary>
public readonly record struct ProjectPoolSettings(int PoolCap, TimeSpan IdleTimeout);
