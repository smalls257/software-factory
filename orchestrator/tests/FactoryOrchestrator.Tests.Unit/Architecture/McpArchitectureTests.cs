using System.Reflection;
using FactoryOrchestrator.Mcp.Tools;
using NetArchTest.Rules;

namespace FactoryOrchestrator.Tests.Unit.Architecture;

public class McpArchitectureTests
{
    // Mcp is a direct project reference, so we can anchor via typeof rather than Assembly.Load.
    private static readonly Assembly McpAssembly = typeof(RunTools).Assembly;

    /// <summary>Enforces ORCH-MCP-R004</summary>
    [Fact]
    public void ToolClasses_AreSealed()
    {
        var toolClasses = Types.InAssembly(McpAssembly)
            .That().HaveNameEndingWith("Tools")
            .And().AreClasses()
            .GetTypes();

        var violations = toolClasses
            .Where(t => !t.IsSealed)
            .Select(t => t.Name)
            .ToList();

        Assert.True(violations.Count == 0,
            $"Tool classes not sealed:\n{string.Join("\n", violations)}");
    }
}
