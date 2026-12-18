using System.Reflection;
using System.Runtime.CompilerServices;
using FactoryOrchestrator.Core.Interfaces;
using NetArchTest.Rules;

namespace FactoryOrchestrator.Tests.Unit.Architecture;

public class CoreArchitectureTests
{
    private static readonly Assembly CoreAssembly = typeof(ITaskRepository).Assembly;

    /// <summary>Enforces ORCH-CORE-R004</summary>
    [Fact(Skip = "ORCH-CORE-V001: IProjectRepository (12), IRunRepository (18) still exceed limit — pending decomposition")]
    public void CoreInterfaces_DeclareAtMostSevenPublicMethods()
    {
        var interfaces = Types.InAssembly(CoreAssembly)
            .That().AreInterfaces()
            .And().ResideInNamespace("FactoryOrchestrator.Core.Interfaces")
            .GetTypes();

        var violations = interfaces
            .Where(i => i.GetMethods(BindingFlags.Public | BindingFlags.Instance)
                .Count(m => !m.IsSpecialName) > 7)
            .Select(i => $"{i.Name}: {i.GetMethods(BindingFlags.Public | BindingFlags.Instance).Count(m => !m.IsSpecialName)} methods")
            .ToList();

        Assert.True(violations.Count == 0,
            $"Interfaces exceeding 7-method limit:\n{string.Join("\n", violations)}");
    }

    /// <summary>Enforces ORCH-CORE-R005</summary>
    [Fact]
    public void CoreInterfaces_NamesDontContainTechnologyTerms()
    {
        var bannedTechNames = new[] { "Temporal", "Redis", "Postgres", "Npgsql", "Dapper", "SignalR" };

        var interfaces = Types.InAssembly(CoreAssembly)
            .That().AreInterfaces()
            .And().ResideInNamespace("FactoryOrchestrator.Core.Interfaces")
            .GetTypes();

        var violations = interfaces
            .Where(i => bannedTechNames.Any(t => i.Name.Contains(t)))
            .Select(i => i.Name)
            .ToList();

        Assert.True(violations.Count == 0,
            $"Interfaces with technology names:\n{string.Join("\n", violations)}");
    }

    /// <summary>Enforces ORCH-CORE-R006</summary>
    [Fact]
    public void CoreInterfaces_AsyncMethodsEndInAsync()
    {
        var interfaces = Types.InAssembly(CoreAssembly)
            .That().AreInterfaces()
            .And().ResideInNamespace("FactoryOrchestrator.Core.Interfaces")
            .GetTypes();

        var violations = interfaces
            .SelectMany(i => i.GetMethods(BindingFlags.Public | BindingFlags.Instance)
                .Where(m => !m.IsSpecialName
                    && (m.ReturnType == typeof(Task)
                        || (m.ReturnType.IsGenericType && m.ReturnType.GetGenericTypeDefinition() == typeof(Task<>)))
                    && !m.Name.EndsWith("Async"))
                .Select(m => $"{i.Name}.{m.Name}"))
            .ToList();

        Assert.True(violations.Count == 0,
            $"Async methods not ending in 'Async':\n{string.Join("\n", violations)}");
    }

    /// <summary>Enforces ORCH-CORE-R007</summary>
    [Fact]
    public void CoreModels_HaveNoMethodBodies()
    {
        // Records synthesize ToString/Equals/GetHashCode/<Clone>$/Deconstruct — these are
        // compiler-generated and must be excluded or the rule fires on every record type.
        var models = Types.InAssembly(CoreAssembly)
            .That().ResideInNamespace("FactoryOrchestrator.Core.Models")
            .And().ArePublic()
            .GetTypes();

        var violations = models
            .SelectMany(t => t.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly)
                .Where(m => !m.IsSpecialName
                    && m.DeclaringType == t
                    && m.GetCustomAttribute<CompilerGeneratedAttribute>() is null)
                .Select(m => $"{t.Name}.{m.Name}"))
            .ToList();

        Assert.True(violations.Count == 0,
            $"Model types with method bodies:\n{string.Join("\n", violations)}");
    }
}
