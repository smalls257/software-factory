using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class GetTaskActivityHandlerTests
{
    private readonly InMemoryTaskStore _store = new();
    private readonly IRunRepository _runs = Substitute.For<IRunRepository>();
    private readonly IRunOutputRepository _output = Substitute.For<IRunOutputRepository>();

    private GetTaskActivityHandler Sut() => new(_store, _runs, _output);

    [Fact]
    public async Task MergesTheTasksRunsAndTheirChildRunsBySequence()
    {
        var task = _store.Seed(FactoryTaskStatus.Running);
        Guid runId = Guid.NewGuid(), childId = Guid.NewGuid();
        _runs.ListAsync(task.Id, Arg.Any<CancellationToken>()).Returns(new List<Run> { new() { Id = runId } });
        _runs.ListChildrenAsync(runId, Arg.Any<CancellationToken>()).Returns(new List<Run> { new() { Id = childId } });
        Chunks(runId, Chunk(100, "code", "own-1"), Chunk(103, "code", "own-2"));
        Chunks(childId, Chunk(101, "review", "child-1"));

        var result = await Sut().Handle(new GetTaskActivityQuery(task.Id, 0, 100), default);

        Assert.Equal([100L, 101L, 103L], result.Select(e => e.Seq));
        Assert.Equal(["run", "child_run", "run"], result.Select(e => e.Source));
    }

    [Fact]
    public async Task StopsAtTheLimit_AfterOrderingAcrossRuns()
    {
        var task = _store.Seed(FactoryTaskStatus.Running);
        var runId = Guid.NewGuid();
        _runs.ListAsync(task.Id, Arg.Any<CancellationToken>()).Returns(new List<Run> { new() { Id = runId } });
        _runs.ListChildrenAsync(runId, Arg.Any<CancellationToken>()).Returns(new List<Run>());
        Chunks(runId, Chunk(1, "n", "a"), Chunk(2, "n", "b"), Chunk(3, "n", "c"));

        var result = await Sut().Handle(new GetTaskActivityQuery(task.Id, 0, 2), default);

        Assert.Equal([1L, 2L], result.Select(e => e.Seq));
    }

    [Fact]
    public async Task ReturnsNothing_WhenTheTaskDoesNotExist()
    {
        var result = await Sut().Handle(new GetTaskActivityQuery(Guid.NewGuid(), 0, 100), default);

        Assert.Empty(result);
    }

    private void Chunks(Guid runId, params RunOutputChunk[] chunks) =>
        _output.GetAfterAsync(runId, 0, Arg.Any<int>(), Arg.Any<CancellationToken>())
            .Returns(((IEnumerable<RunOutputChunk>)chunks, chunks.Max(c => c.Seq)));

    private static RunOutputChunk Chunk(long seq, string node, string content) =>
        new() { Seq = seq, Stream = "stdout", Content = content, Node = node };
}
