using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class CreateTaskHandlerTests
{
    private const string Loop = "sf-acceptance@4";

    private readonly InMemoryTaskStore _store = new();
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly CreateTaskHandler _sut;

    public CreateTaskHandlerTests() =>
        _sut = new CreateTaskHandler(_store, _store, Options.Create(new SchedulerOptions { MaxQueueDepth = 2 }), _projects);

    private async Task<Result<FactoryTask, CreateTaskFailure>> Create(CreateTaskCommand cmd) => await _sut.Handle(cmd, default);

    [Fact]
    public async Task AcceptsAnExactLoopRef_AndStoresItOnTheTask()
    {
        var result = await Create(new CreateTaskCommand("Fix the login bug", "acme/api", Loop));

        Assert.True(result.IsSuccess);
        Assert.Equal(Loop, _store.Get(result.Value.Id).LoopRef);
        Assert.Equal(FactoryTaskStatus.Queued, result.Value.Status);
    }

    [Theory]
    [InlineData("sf-acceptance")]
    [InlineData("sf-acceptance@latest")]
    [InlineData("sf-acceptance@1.2")]
    [InlineData(" ")]
    [InlineData("")]
    public async Task RefusesALoopRefThatIsNotAnExactVersion_AndStoresNothing(string loopRef)
    {
        var result = await Create(new CreateTaskCommand("Fix", "acme/api", loopRef));

        Assert.True(result.IsFailure);
        Assert.Equal(CreateTaskFailureKind.InvalidLoopRef, result.Error.Kind);
        Assert.Empty(_store.All);
    }

    [Fact]
    public async Task StoresLoopParamsAsTheExactJsonObjectTheCallerSent()
    {
        const string loopParams = """{"branch":"main","retries":3,"nested":{"a":[1,2]}}""";

        var result = await Create(new CreateTaskCommand("Fix", "acme/api", Loop, LoopParamsJson: loopParams));

        Assert.Equal(loopParams, _store.Get(result.Value.Id).LoopParamsJson);
    }

    [Fact]
    public async Task LeavesLoopParamsNull_WhenTheLoopTakesNone()
    {
        var result = await Create(new CreateTaskCommand("Fix", "acme/api", Loop));

        Assert.Null(_store.Get(result.Value.Id).LoopParamsJson);
    }

    [Theory]
    [InlineData("[1,2]")]
    [InlineData("\"text\"")]
    [InlineData("42")]
    [InlineData("null")]
    [InlineData("{\"unterminated\":")]
    [InlineData("{} trailing")]
    [InlineData("")]
    public async Task RefusesLoopParamsThatAreNotAJsonObject(string loopParams)
    {
        var result = await Create(new CreateTaskCommand("Fix", "acme/api", Loop, LoopParamsJson: loopParams));

        Assert.True(result.IsFailure);
        Assert.Equal(CreateTaskFailureKind.InvalidLoopParams, result.Error.Kind);
        Assert.Empty(_store.All);
    }

    [Fact]
    public async Task UsesTheFirstEightyCharactersOfTheDescriptionAsTheTitle_WhenNoneIsGiven()
    {
        var result = await Create(new CreateTaskCommand(new string('x', 200), "acme/api", Loop));

        Assert.Equal(80, result.Value.Title.Length);
    }

    [Fact]
    public async Task RefusesWhenTheQueueIsFull_ButHoldTasksBypassTheLimit()
    {
        _store.Seed(FactoryTaskStatus.Queued);
        _store.Seed(FactoryTaskStatus.Queued);

        var refused = await Create(new CreateTaskCommand("Fix", "acme/api", Loop));
        var held = await Create(new CreateTaskCommand("Fix", "acme/api", Loop, Hold: true));

        Assert.Equal(CreateTaskFailureKind.QueueFull, refused.Error.Kind);
        Assert.Equal(FactoryTaskStatus.Hold, held.Value.Status);
    }

    [Fact]
    public async Task ResolvesTheRepoUrlFromTheProject_WhenNoneIsGiven()
    {
        var projectId = ProjectWithRepo("acme/api", "https://github.com/acme/api");

        var result = await Create(new CreateTaskCommand("Fix", "ACME/API", Loop, ProjectId: projectId));

        Assert.Equal("https://github.com/acme/api", result.Value.RepoUrl);
    }

    [Fact]
    public async Task RefusesARepoTheProjectDoesNotRegister()
    {
        var projectId = ProjectWithRepo("acme/api", "https://github.com/acme/api");

        var result = await Create(new CreateTaskCommand("Fix", "acme/other", Loop, ProjectId: projectId));

        Assert.Equal(CreateTaskFailureKind.UnknownRepo, result.Error.Kind);
        Assert.Empty(_store.All);
    }

    [Fact]
    public async Task RecordsTheDependenciesTheTaskWaitsOn()
    {
        var upstream = _store.Seed(FactoryTaskStatus.Running);

        var result = await Create(new CreateTaskCommand("Fix", "acme/api", Loop, DependsOn: [upstream.Id]));

        Assert.Equal([upstream.Id], _store.DependenciesOf(result.Value.Id));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Cancelled)]
    [InlineData(FactoryTaskStatus.Failed)]
    public async Task RefusesADependencyThatCanNeverComplete(FactoryTaskStatus status)
    {
        var dead = _store.Seed(status);

        var result = await Create(new CreateTaskCommand("Fix", "acme/api", Loop, DependsOn: [dead.Id]));

        Assert.Equal(CreateTaskFailureKind.DeadDependency, result.Error.Kind);
        Assert.Contains(dead.Id.ToString(), result.Error.Detail);
        Assert.Single(_store.All);
    }

    [Fact]
    public async Task RefusesADependencyThatDoesNotExist()
    {
        var result = await Create(new CreateTaskCommand("Fix", "acme/api", Loop, DependsOn: [Guid.NewGuid()]));

        Assert.Equal(CreateTaskFailureKind.DeadDependency, result.Error.Kind);
        Assert.Empty(_store.All);
    }

    private Guid ProjectWithRepo(string repo, string repoUrl)
    {
        var project = new Project { Id = Guid.NewGuid(), Repos = [new ProjectRepo { Repo = repo, RepoUrl = repoUrl }] };
        _projects.GetByIdAsync(project.Id, Arg.Any<CancellationToken>()).Returns(Maybe.From(project));
        return project.Id;
    }
}
