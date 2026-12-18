using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Projects;

public class CreateProjectHandlerTests
{
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly CreateProjectHandler _sut;

    public CreateProjectHandlerTests()
    {
        _sut = new CreateProjectHandler(_projects);

        _projects.CreateAsync(Arg.Any<Project>(), Arg.Any<CancellationToken>())
                 .Returns(x => x.Arg<Project>());
    }

    [Fact]
    public async Task CreateProject_CreatesProjectWithNameAndDescription()
    {
        var cmd = new CreateProjectCommand("My Project", "A great project");

        var result = await _sut.Handle(cmd, default);

        Assert.Equal("My Project", result.Name);
        Assert.Equal("A great project", result.Description);
    }

    [Fact]
    public async Task CreateProject_CallsRepository()
    {
        var cmd = new CreateProjectCommand("My Project", "A great project");

        await _sut.Handle(cmd, default);

        await _projects.Received(1).CreateAsync(Arg.Any<Project>(), Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task Handle_WithoutJiraKey_LeavesJiraKeyNull()
    {
        var cmd = new CreateProjectCommand(Name: "p", Description: "", JiraProjectKey: null);

        var project = await _sut.Handle(cmd, CancellationToken.None);

        Assert.Null(project.JiraProjectKey);
    }

    [Fact]
    public async Task Handle_WithJiraKey_StoresJiraKey()
    {
        var cmd = new CreateProjectCommand(Name: "p", Description: "", JiraProjectKey: "PROJ");

        var project = await _sut.Handle(cmd, CancellationToken.None);

        Assert.Equal("PROJ", project.JiraProjectKey);
    }
}

public class AddGoalHandlerTests
{
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly AddGoalHandler _sut;

    private static readonly Guid _projectId = Guid.NewGuid();

    public AddGoalHandlerTests()
    {
        _sut = new AddGoalHandler(_projects);

        _projects.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
                 .Returns(Maybe<Project>.From(new Project { Id = _projectId }));

        _projects.AddGoalAsync(Arg.Any<ProjectGoal>(), Arg.Any<CancellationToken>())
                 .Returns(x => x.Arg<ProjectGoal>());
    }

    [Fact]
    public async Task AddGoal_ThrowsKeyNotFound_WhenProjectDoesNotExist()
    {
        _projects.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
                 .Returns(Maybe<Project>.None);

        var cmd = new AddGoalCommand(_projectId, "Ship the feature");

        await Assert.ThrowsAsync<KeyNotFoundException>(() => _sut.Handle(cmd, default).AsTask());
    }

    [Fact]
    public async Task AddGoal_CreatesGoalWithCorrectProjectId()
    {
        var cmd = new AddGoalCommand(_projectId, "Ship the feature");

        var result = await _sut.Handle(cmd, default);

        Assert.Equal(_projectId, result.ProjectId);
        Assert.Equal("Ship the feature", result.Description);
    }
}

public class UpdateGoalHandlerTests
{
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly UpdateGoalHandler _sut;

    private static readonly Guid _projectId = Guid.NewGuid();
    private static readonly Guid _goalId = Guid.NewGuid();

    public UpdateGoalHandlerTests()
    {
        _sut = new UpdateGoalHandler(_projects);

        _projects.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
                 .Returns(Maybe<Project>.From(new Project
                 {
                     Id = _projectId,
                     Goals = [new ProjectGoal { Id = _goalId, ProjectId = _projectId }],
                 }));
    }

    [Fact]
    public async Task UpdateGoal_ThrowsKeyNotFound_WhenProjectDoesNotExist()
    {
        _projects.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
                 .Returns(Maybe<Project>.None);

        var cmd = new UpdateGoalCommand(_projectId, _goalId, GoalStatus.Completed);

        await Assert.ThrowsAsync<KeyNotFoundException>(() => _sut.Handle(cmd, default).AsTask());
    }

    [Fact]
    public async Task UpdateGoal_ThrowsKeyNotFound_WhenGoalDoesNotExist()
    {
        _projects.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
                 .Returns(Maybe<Project>.From(new Project { Id = _projectId, Goals = [] }));

        var cmd = new UpdateGoalCommand(_projectId, _goalId, GoalStatus.Completed);

        await Assert.ThrowsAsync<KeyNotFoundException>(() => _sut.Handle(cmd, default).AsTask());
    }

    [Fact]
    public async Task UpdateGoal_UpdatesGoalStatus()
    {
        var cmd = new UpdateGoalCommand(_projectId, _goalId, GoalStatus.Completed);

        await _sut.Handle(cmd, default);

        await _projects.Received(1).UpdateGoalAsync(
            Arg.Is<ProjectGoal>(g => g.Id == _goalId && g.Status == GoalStatus.Completed),
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task UpdateGoal_SetsCompletedAt_WhenStatusIsNotActive()
    {
        var before = DateTime.UtcNow;
        var cmd = new UpdateGoalCommand(_projectId, _goalId, GoalStatus.Completed);

        await _sut.Handle(cmd, default);

        await _projects.Received(1).UpdateGoalAsync(
            Arg.Is<ProjectGoal>(g => g.CompletedAt.HasValue && g.CompletedAt.Value >= before),
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task UpdateGoal_ClearsCompletedAt_WhenStatusIsActive()
    {
        var cmd = new UpdateGoalCommand(_projectId, _goalId, GoalStatus.Active);

        await _sut.Handle(cmd, default);

        await _projects.Received(1).UpdateGoalAsync(
            Arg.Is<ProjectGoal>(g => g.CompletedAt == null),
            Arg.Any<CancellationToken>());
    }
}
