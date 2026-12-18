using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class ListTasksHandlerTests
{
    private readonly ITaskRepository _tasks = Substitute.For<ITaskRepository>();
    private readonly ListTasksHandler _sut;

    public ListTasksHandlerTests() => _sut = new ListTasksHandler(_tasks);

    [Fact]
    public async Task Handle_PassesFiltersToRepository()
    {
        var expected = new List<FactoryTask> { new() { Id = Guid.NewGuid() } };
        _tasks.ListAsync(FactoryTaskStatus.Running, "my-repo", null, ct: Arg.Any<CancellationToken>())
              .Returns(expected);

        var result = await _sut.Handle(
            new ListTasksQuery(FactoryTaskStatus.Running, "my-repo"), default);

        Assert.Equal(expected, result);
    }

    [Fact]
    public async Task Handle_WorksWithNoFilters()
    {
        var expected = Array.Empty<FactoryTask>();
        _tasks.ListAsync(null, null, null, ct: Arg.Any<CancellationToken>()).Returns(expected);

        var result = await _sut.Handle(new ListTasksQuery(), default);

        Assert.Empty(result);
    }
}
