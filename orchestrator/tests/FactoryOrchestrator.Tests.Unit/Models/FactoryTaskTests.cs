using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Models;

public class FactoryTaskTests
{
    [Fact]
    public void NewTask_LoopRefAndParams_AreNullByDefault()
    {
        var task = new FactoryTask();
        Assert.Null(task.LoopRef);
        Assert.Null(task.LoopParamsJson);
    }
}
