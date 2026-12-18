using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class GetTaskHandlerTests
{
    private readonly InMemoryTaskStore _store = new();

    [Fact]
    public async Task ReturnsTheTaskWithItsLoopBinding_WhenFound()
    {
        var task = _store.Seed(FactoryTaskStatus.Queued);
        task.LoopParamsJson = """{"branch":"main"}""";

        var result = await new GetTaskHandler(_store).Handle(new GetTaskQuery(task.Id), default);

        Assert.Equal("build@1", result!.LoopRef);
        Assert.Equal("""{"branch":"main"}""", result.LoopParamsJson);
    }

    [Fact]
    public async Task ReturnsNull_WhenNotFound()
    {
        var result = await new GetTaskHandler(_store).Handle(new GetTaskQuery(Guid.NewGuid()), default);

        Assert.Null(result);
    }
}
