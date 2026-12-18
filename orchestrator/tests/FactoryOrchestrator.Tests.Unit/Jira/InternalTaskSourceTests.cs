using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Jira;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Jira;

public sealed class InternalTaskSourceTests
{
    private readonly ITaskRepository _repo = Substitute.For<ITaskRepository>();
    private readonly InternalTaskSource _sut;

    public InternalTaskSourceTests()
    {
        _sut = new InternalTaskSource(_repo);
    }

    [Fact]
    public async Task CreateAsync_delegates_to_repository()
    {
        var task = new FactoryTask { Title = "Test", Repo = "org/repo" };
        _repo.CreateAsync(task, Arg.Any<CancellationToken>()).Returns(task);

        var result = await _sut.CreateAsync(task);

        Assert.Equal("Test", result.Title);
        await _repo.Received(1).CreateAsync(task, Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task GetByIdAsync_delegates_to_repository()
    {
        var id = Guid.NewGuid();
        var task = new FactoryTask { Id = id, Title = "Found" };
        _repo.GetByIdAsync(id, Arg.Any<CancellationToken>()).Returns(Maybe<FactoryTask>.From(task));

        var result = await _sut.GetByIdAsync(id);

        Assert.True(result.HasValue);
        Assert.Equal("Found", result.Value.Title);
        await _repo.Received(1).GetByIdAsync(id, Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task ListAsync_delegates_to_repository()
    {
        var tasks = new List<FactoryTask> { new() { Title = "T1" } };
        _repo.ListAsync(Arg.Any<FactoryTaskStatus?>(), Arg.Any<string?>(),
            Arg.Any<Guid?>(), Arg.Any<string?>(), Arg.Any<int?>(), Arg.Any<int?>(),
            Arg.Any<CancellationToken>()).Returns(tasks);

        var result = await _sut.ListAsync(status: FactoryTaskStatus.Queued);

        Assert.Single(result);
        await _repo.Received(1).ListAsync(
            FactoryTaskStatus.Queued,
            Arg.Any<string?>(),
            Arg.Any<Guid?>(),
            null,
            Arg.Any<int?>(),
            Arg.Any<int?>(),
            Arg.Any<CancellationToken>());
    }
}
