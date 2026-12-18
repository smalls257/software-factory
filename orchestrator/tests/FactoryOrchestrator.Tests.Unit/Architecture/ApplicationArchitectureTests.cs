using System.Reflection;
using FactoryOrchestrator.Application.Runs;
using NetArchTest.Rules;

namespace FactoryOrchestrator.Tests.Unit.Architecture;

public class ApplicationArchitectureTests
{
    private static readonly Assembly AppAssembly = typeof(ApproveGateCommand).Assembly;

    /// <summary>Enforces ORCH-APP-R004</summary>
    [Fact]
    public void Handlers_AreSealed()
    {
        var handlers = Types.InAssembly(AppAssembly)
            .That().HaveNameEndingWith("Handler")
            .And().AreClasses()
            .GetTypes();

        var violations = handlers
            .Where(h => !h.IsSealed)
            .Select(h => h.Name)
            .ToList();

        Assert.True(violations.Count == 0,
            $"Handlers not sealed:\n{string.Join("\n", violations)}");
    }

    /// <summary>Enforces ORCH-APP-R003</summary>
    [Fact]
    public void Commands_AreRecords()
    {
        var commands = Types.InAssembly(AppAssembly)
            .That().HaveNameEndingWith("Command")
            .GetTypes();

        var violations = commands
            .Where(c => c.GetMethod("<Clone>$", BindingFlags.Public | BindingFlags.Instance) is null)
            .Select(c => c.Name)
            .ToList();

        Assert.True(violations.Count == 0,
            $"Commands not records:\n{string.Join("\n", violations)}");
    }

    /// <summary>Enforces ORCH-APP-R006</summary>
    [Fact]
    public void HandlerConstructors_InjectOnlyInterfaces()
    {
        var handlers = Types.InAssembly(AppAssembly)
            .That().HaveNameEndingWith("Handler")
            .And().AreClasses()
            .GetTypes();

        var violations = new List<string>();
        foreach (var handler in handlers)
        {
            var ctorParams = handler.GetConstructors()
                .SelectMany(c => c.GetParameters());

            foreach (var p in ctorParams)
            {
                var paramType = p.ParameterType;
                if (paramType.IsInterface) continue;
                if (paramType.IsGenericType && paramType.GetGenericTypeDefinition().Name.StartsWith("ILogger")) continue;
                // TimeProvider is the runtime's own abstract seam over the clock (swapped for a fake in
                // tests); wrapping it in a factory-specific interface would add a type and no isolation.
                if (paramType == typeof(TimeProvider)) continue;
                violations.Add($"{handler.Name} injects concrete type {paramType.Name} ({p.Name})");
            }
        }

        Assert.True(violations.Count == 0,
            $"Handler constructor violations:\n{string.Join("\n", violations)}");
    }
}
