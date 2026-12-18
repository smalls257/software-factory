using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Projects;

public class UpdateProjectConfigHandlerTests
{
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly UpdateProjectConfigHandler _sut;
    private readonly Guid _projectId = Guid.NewGuid();

    public UpdateProjectConfigHandlerTests()
    {
        _sut = new UpdateProjectConfigHandler(_projects, NullLogger<UpdateProjectConfigHandler>.Instance);
        _projects.GetByIdAsync(_projectId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new Project { Id = _projectId, Name = "payments-service" }));
    }

    [Fact]
    public async Task Handle_UpdatesLoopSlotsIntakeFilterAndJiraKey_UnwrappingJsonElements()
    {
        using var doc = JsonDocument.Parse("""{"stack":"python","max_retries":3,"strict":true}""");
        var rawSlots = doc.RootElement.EnumerateObject()
            .ToDictionary(p => p.Name, p => (object?)p.Value.Clone());
        var filter = new JiraIntakeFilter
        {
            IssueTypes = ["Sub-task", "Bug", "Sub-task"],
            Statuses = [" Ready for Dev "],
            IncludeLabels = ["factory-ready"],
            ExcludeLabels = ["pci-manual-only"],
            ParentEpic = " PAY-400 ",
            IntakeMode = "auto_run",
        };

        var result = await _sut.Handle(
            new UpdateProjectConfigCommand(_projectId, " delivery_pipeline@1 ", rawSlots, filter, " PAY "),
            CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal("delivery_pipeline@1", result.Value.DefaultLoopRef);
        Assert.Equal("PAY", result.Value.JiraProjectKey);
        Assert.Equal("python", Assert.IsType<string>(result.Value.SlotOverrides["stack"]));
        Assert.Equal(3L, Assert.IsType<long>(result.Value.SlotOverrides["max_retries"]));
        Assert.True(Assert.IsType<bool>(result.Value.SlotOverrides["strict"]));
        Assert.Equal(["Sub-task", "Bug"], result.Value.IntakeFilter.IssueTypes);
        Assert.Equal(["Ready for Dev"], result.Value.IntakeFilter.Statuses);
        Assert.Equal("PAY-400", result.Value.IntakeFilter.ParentEpic);
        Assert.Equal("auto_run", result.Value.IntakeFilter.IntakeMode);

        await _projects.Received(1).UpdateConfigAsync(
            _projectId,
            "delivery_pipeline@1",
            Arg.Is<IReadOnlyDictionary<string, object?>>(d => (string?)d["stack"] == "python"),
            Arg.Is<JiraIntakeFilter>(f => f.ParentEpic == "PAY-400" && f.IntakeMode == "auto_run"),
            "PAY",
            null,
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task Handle_ReturnsProjectNotFound_WhenProjectMissing()
    {
        var unknownId = Guid.NewGuid();
        _projects.GetByIdAsync(unknownId, Arg.Any<CancellationToken>()).Returns(Maybe<Project>.None);

        var result = await _sut.Handle(
            new UpdateProjectConfigCommand(unknownId, "feature_pr@2", null, null, null),
            CancellationToken.None);

        Assert.True(result.IsFailure);
        Assert.Equal(UpdateProjectConfigError.ProjectNotFound, result.Error);
    }

    [Fact]
    public async Task Handle_ReturnsInvalidIntakeMode_WhenModeUnsupported()
    {
        var invalidFilter = new JiraIntakeFilter { IntakeMode = "yolo_mode" };

        var result = await _sut.Handle(
            new UpdateProjectConfigCommand(_projectId, "feature_pr@2", null, invalidFilter, null),
            CancellationToken.None);

        Assert.True(result.IsFailure);
        Assert.Equal(UpdateProjectConfigError.InvalidIntakeMode, result.Error);
        await _projects.DidNotReceiveWithAnyArgs().UpdateConfigAsync(default, null, null!, null!, null, null);
    }

    [Fact]
    public async Task Handle_DefaultsNullFilterAndClearsBlankLoopRef()
    {
        var result = await _sut.Handle(
            new UpdateProjectConfigCommand(_projectId, "   ", null, null, ""),
            CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Null(result.Value.DefaultLoopRef);
        Assert.Null(result.Value.JiraProjectKey);
        Assert.Empty(result.Value.SlotOverrides);
        Assert.Equal("manual_queue", result.Value.IntakeFilter.IntakeMode);
    }
}
