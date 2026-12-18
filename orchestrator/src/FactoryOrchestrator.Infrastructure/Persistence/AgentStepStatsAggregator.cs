namespace FactoryOrchestrator.Infrastructure.Persistence;

public enum InvocationOrigin { Autonomous, Manual, Unknown }

/// <summary>One bucket of run_steps rows sharing node, outcome and the origin facts of their task.</summary>
public sealed record StepGroupRow(
    string NodeName, string StepStatus, string? TaskCreatedBy, bool TaskHasTriggerFiring, int Count);

/// <summary>
/// Fleet Pulse counts loop steps, not chat messages: chat roles never appear in run_steps, so a
/// conversation-based count reported zeros for every agent that actually ran.
/// </summary>
public sealed record AgentInvocationStats(
    string AgentName,
    int TotalInvocations,
    int AutonomousInvocations,
    int ManualInvocations,
    int UnknownInvocations,
    int StepsCompleted,
    int StepsFailed);

public static class AgentStepStatsAggregator
{
    // Unknown stays its own bucket: a task with no recorded origin must not inflate "manual".
    public static InvocationOrigin OriginOf(string? createdBy, bool hasTriggerFiring)
    {
        if (hasTriggerFiring) return InvocationOrigin.Autonomous;
        if (string.IsNullOrWhiteSpace(createdBy)) return InvocationOrigin.Unknown;
        return createdBy == "human" ? InvocationOrigin.Manual : InvocationOrigin.Autonomous;
    }

    public static IReadOnlyList<AgentInvocationStats> Aggregate(IEnumerable<StepGroupRow> rows) =>
        rows.GroupBy(r => r.NodeName)
            .Select(g => StatsFor(g.Key, g.ToList()))
            .OrderByDescending(s => s.TotalInvocations)
            .ThenBy(s => s.AgentName, StringComparer.Ordinal)
            .ToList();

    private static AgentInvocationStats StatsFor(string name, List<StepGroupRow> rows)
    {
        int Count(InvocationOrigin o) => rows
            .Where(r => OriginOf(r.TaskCreatedBy, r.TaskHasTriggerFiring) == o).Sum(r => r.Count);
        int WithStatus(string s) => rows.Where(r => r.StepStatus == s).Sum(r => r.Count);
        return new AgentInvocationStats(
            name, rows.Sum(r => r.Count),
            Count(InvocationOrigin.Autonomous), Count(InvocationOrigin.Manual), Count(InvocationOrigin.Unknown),
            WithStatus("completed"), WithStatus("failed"));
    }
}
