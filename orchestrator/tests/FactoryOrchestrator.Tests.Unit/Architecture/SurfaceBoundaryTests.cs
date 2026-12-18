using System.Reflection;
using FactoryOrchestrator.Application.Runs;   // marker type in the Application assembly
using NetArchTest.Rules;

namespace FactoryOrchestrator.Tests.Unit.Architecture;

/// <summary>
/// PH7 vertical surface boundary (DG-2a). The directed invariant:
///   control-plane-core MUST NOT depend on conversation or IDE surfaces
///   (this is what lets the scheduler host pull control-plane code without
///    dragging chat/IDE code into its deployable);
///   the two products MUST NOT depend on each other.
///   ALLOWED (not asserted): conversation -> control-plane-core.
/// Expressed over current namespaces; auto-upgrades if surfaces are carved
/// into separate assemblies later.
/// </summary>
public class SurfaceBoundaryTests
{
    private static readonly Assembly AppAssembly = typeof(ApproveGateCommand).Assembly;

    private static readonly string[] ConversationNamespaces =
    {
        "FactoryOrchestrator.Application.Conversations",
        "FactoryOrchestrator.Application.Chat",
    };

    /// <summary>ORCH-CARVE-R001: control-plane-core must not reach into the conversation surface (Copilot chat).</summary>
    [Fact]
    public void ControlPlaneCore_DoesNotDependOnConversation()
    {
        var result = Types.InAssembly(AppAssembly)
            .That().ResideInNamespaceStartingWith("FactoryOrchestrator.Application.Runs")
            .Or().ResideInNamespaceStartingWith("FactoryOrchestrator.Application.Tasks")
            .Or().ResideInNamespaceStartingWith("FactoryOrchestrator.Application.Projects")
            .Or().ResideInNamespaceStartingWith("FactoryOrchestrator.Application.Webhooks")
            .ShouldNot().HaveDependencyOnAny(ConversationNamespaces)
            .GetResult();

        Assert.True(result.IsSuccessful,
            "Control-plane-core depends on conversation surface: "
            + string.Join(", ", result.FailingTypeNames ?? new List<string>()));
    }

    /// <summary>ORCH-CARVE-R002: the two products must not depend on each other's Application code.</summary>
    [Fact]
    public void Conversation_DoesNotDependOnIdeSurface()
    {
        // IDE has no Application-layer types; assert conversation stays clear of the
        // IDE infrastructure namespace it would have to reach through.
        var result = Types.InAssembly(AppAssembly)
            .That().ResideInNamespaceStartingWith("FactoryOrchestrator.Application.Chat")
            .ShouldNot().HaveDependencyOnAny(
                "FactoryOrchestrator.Infrastructure.ProcessBuilders")
            .GetResult();

        Assert.True(result.IsSuccessful,
            "Conversation surface depends on IDE infrastructure: "
            + string.Join(", ", result.FailingTypeNames ?? new List<string>()));
    }

    /// <summary>ORCH-SCHED-R002: the scheduler host must not reference conversation/IDE code.</summary>
    [Fact]
    public void SchedulerHost_DoesNotDependOnConversationOrIde()
    {
        var schedulerAssembly = typeof(FactoryOrchestrator.Scheduler.SchedulerService).Assembly;

        var result = Types.InAssembly(schedulerAssembly)
            .That().AreClasses()
            .ShouldNot().HaveDependencyOnAny(
                "FactoryOrchestrator.Application.Conversations",
                "FactoryOrchestrator.Application.Chat",
                "FactoryOrchestrator.Infrastructure.Pi",
                "FactoryOrchestrator.Infrastructure.ProcessBuilders")
            .GetResult();

        Assert.True(result.IsSuccessful,
            "Scheduler host depends on conversation/IDE surface: "
            + string.Join(", ", result.FailingTypeNames ?? new List<string>()));
    }
}
