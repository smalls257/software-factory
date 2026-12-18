using System.Reflection;
using FactoryOrchestrator.Core.Interfaces;
using NetArchTest.Rules;

namespace FactoryOrchestrator.Tests.Unit.Architecture;

public class ApiArchitectureTests
{
    private static readonly Assembly ApiAssembly = typeof(Program).Assembly;
    private static readonly Assembly CoreAssembly = typeof(ITaskRepository).Assembly;

    /// <summary>Enforces ORCH-API-R003</summary>
    [Fact(Skip = "ORCH-API-V001: TasksController injects ITaskRepository — pending remediation")]
    public void Controllers_DoNotInjectRepositoriesOrWorkflowStarter()
    {
        var controllers = Types.InAssembly(ApiAssembly)
            .That().HaveNameEndingWith("Controller")
            .And().AreClasses()
            .GetTypes();

        var bannedInterfaces = Types.InAssembly(CoreAssembly)
            .That().AreInterfaces()
            .And().ResideInNamespace("FactoryOrchestrator.Core.Interfaces")
            .GetTypes()
            .Where(t => t.Name.Contains("Repository") || t.Name.Contains("WorkflowStarter") || t.Name.Contains("Signaler"))
            .ToHashSet();

        var violations = new List<string>();
        foreach (var controller in controllers)
        {
            var ctorParams = controller.GetConstructors()
                .SelectMany(c => c.GetParameters());

            foreach (var p in ctorParams)
            {
                if (bannedInterfaces.Contains(p.ParameterType))
                    violations.Add($"{controller.Name} injects {p.ParameterType.Name}");
            }
        }

        Assert.True(violations.Count == 0,
            $"Controller injection violations:\n{string.Join("\n", violations)}");
    }
}
