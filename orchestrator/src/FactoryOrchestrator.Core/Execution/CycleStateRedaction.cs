using System.Text.Json.Nodes;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// Cycle state written before worker-owned secrets carried the provider env a run resolved. Migration 67
/// scrubs stored rows; this keeps any row a stale worker still writes from reaching an API reader.
/// </summary>
public static class CycleStateRedaction
{
    public static RunCycle WithoutProviderEnv(RunCycle cycle) =>
        cycle with { StateJson = WithoutProviderEnv(cycle.StateJson) };

    public static string? WithoutProviderEnv(string? stateJson)
    {
        if (stateJson is null || JsonNode.Parse(stateJson) is not JsonObject state) return stateJson;
        return state.Remove("provider_env") ? state.ToJsonString() : stateJson;
    }
}
