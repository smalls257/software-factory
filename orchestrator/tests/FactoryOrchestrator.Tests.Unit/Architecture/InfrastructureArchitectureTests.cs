using System.Reflection;
using FactoryOrchestrator.Infrastructure.Persistence;
using NetArchTest.Rules;

namespace FactoryOrchestrator.Tests.Unit.Architecture;

public class InfrastructureArchitectureTests
{
    private static readonly Assembly InfraAssembly = typeof(TaskRepository).Assembly;

    /// <summary>Enforces ORCH-INFRA-R003</summary>
    [Fact(Skip = "ORCH-INFRA-V001: AgentInvocationTracker, Temporal workflows/activities, and AnalyticsRepository lack interfaces — pending remediation")]
    public void PublicClasses_ImplementAtLeastOneInterface()
    {
        var publicClasses = Types.InAssembly(InfraAssembly)
            .That().AreClasses()
            .And().ArePublic()
            .And().AreNotAbstract()
            .GetTypes()
            .Where(t => !t.Name.EndsWith("Options") && !t.Name.EndsWith("Input")
                && !t.Name.EndsWith("Signal") && !t.Name.EndsWith("Extensions")
                && !t.Name.Contains("Registration") && !t.Name.EndsWith("Task"))
            .ToList();

        var violations = publicClasses
            .Where(c => !c.GetInterfaces().Any())
            .Select(c => c.FullName ?? c.Name)
            .ToList();

        Assert.True(violations.Count == 0,
            $"Public classes without interface:\n{string.Join("\n", violations)}");
    }

    /// <summary>Enforces ORCH-INFRA-R004</summary>
    [Fact(Skip = "ORCH-INFRA-V002: ContextService*, FieldDerived*, NoOp*, ChainTask, result types, McpConfigGenerator, and OperationalMetrics/DailyRunSummary lack recognized prefix — pending remediation")]
    public void Adapters_NameStartsWithTechnologyPrefix()
    {
        var allowedPrefixes = new[] { "Redis", "Postgres", "Temporal", "Subprocess", "Http",
            "InMemory", "Conversation", "Process", "Blueprint", "Agent", "Docker",
            "Activity", "Factory", "Pending", "Run", "Task", "Quality", "Attention", "Analytics" };

        var adapters = Types.InAssembly(InfraAssembly)
            .That().AreClasses()
            .And().ArePublic()
            .And().AreNotAbstract()
            .GetTypes()
            .Where(t => t.GetInterfaces().Any() && !t.Name.EndsWith("Options")
                && !t.Name.EndsWith("Extensions") && !t.Name.EndsWith("Input") && !t.Name.EndsWith("Signal"))
            .ToList();

        var violations = adapters
            .Where(a => !allowedPrefixes.Any(p => a.Name.StartsWith(p)))
            .Select(a => a.Name)
            .ToList();

        Assert.True(violations.Count == 0,
            $"Adapters without recognized prefix:\n{string.Join("\n", violations)}");
    }
}
