using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Runs;

internal static class PausedCycle
{
    public const string AsksForTheMerge = """{"pr_merged": false, "nested_pause": {"at": "wait_for_approval", "state": {"pr_merged": false}}}""";
    public const string AsksToDeploy = """{"pr_merged": true, "nested_pause": {"at": "wait_for_approval", "state": {"pr_merged": true}}}""";

    public static RunCycle With(Guid runId, string? stateJson) => new(
        runId, 0, "waiting_gate", null, null, null, null, null, 0, DateTime.UtcNow, null,
        "gate", stateJson, "[]", null, null, null, 0);
}
