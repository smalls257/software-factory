using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// Merging a pull request answers the question "may this be merged?" and no other. A run that
/// already knew of the merge when it paused, such as one waiting to deploy, is asking something
/// else, and only a person may answer that.
/// </summary>
public static class MergeAsApproval
{
    public static async Task<bool> MergeAnswersGateAsync(this IRunRepository runs, Guid runId, CancellationToken ct)
    {
        var cycles = await runs.GetCyclesAsync(runId, ct);
        return AnswersGate(cycles.LastOrDefault());
    }

    /// <summary>No readable state means the question is unknown, so the merge does not answer it.</summary>
    private static bool AnswersGate(RunCycle? paused)
    {
        if (string.IsNullOrWhiteSpace(paused?.StateJson)) return false;
        using var state = JsonDocument.Parse(paused.StateJson);
        return state.RootElement.ValueKind == JsonValueKind.Object && !KnewOfMerge(state.RootElement);
    }

    // A loop nested in another keeps its own state in the pause, and can itself hold a paused loop.
    private static bool KnewOfMerge(JsonElement state)
    {
        if (Child(state, "pr_merged") is { ValueKind: JsonValueKind.True }) return true;
        for (var pause = Child(state, "nested_pause"); pause is { } current; pause = Child(current, "inner"))
            if (Child(current, "state") is { } nested && KnewOfMerge(nested)) return true;
        return false;
    }

    private static JsonElement? Child(JsonElement parent, string name) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(name, out var value)
        && value.ValueKind != JsonValueKind.Null ? value : null;
}
