using FactoryOrchestrator.Infrastructure.Persistence;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

/// The unblock predicate and the failure cascade only ever run against Postgres, so these pin
/// the parts a schema drift would silently break: the real column name and the status sets.
public class TaskDependencySqlTests
{
    [Fact]
    public void UnblockQuery_WaitsOnEveryDependencyUntilItIsCompleted()
    {
        var sql = TaskRepository.QueuedUnblockedSql;

        Assert.Contains("t.status = 'Queued'", sql);
        Assert.Contains("NOT EXISTS", sql);
        Assert.Contains("JOIN tasks dep ON dep.id = d.depends_on", sql);
        Assert.Contains("dep.status != 'Completed'", sql);
    }

    [Fact]
    public void UnblockQuery_ReadsLoopParamsAsText()
    {
        Assert.Contains("t.loop_params_json::text AS LoopParamsJson", TaskRepository.QueuedUnblockedSql);
    }

    [Fact]
    public void DependencySql_NeverUsesTheColumnNameTheTableDoesNotHave()
    {
        Assert.DoesNotContain("depends_on_task_id", TaskRepository.QueuedUnblockedSql);
        Assert.DoesNotContain("depends_on_task_id", TaskQueue.CascadeFailureToDependentsSql);
    }

    [Fact]
    public void FailureCascade_WalksDependentsRecursively_AndFailsOnlyWaitingOnes()
    {
        var sql = TaskQueue.CascadeFailureToDependentsSql;

        Assert.Contains("WITH RECURSIVE", sql);
        Assert.Contains("d.depends_on = ANY(@failedIds)", sql);
        Assert.Equal(2, CountOccurrences(sql, "t.status IN ('Queued','Hold')"));
        Assert.Contains("SET status='Failed'", sql);
    }

    private static int CountOccurrences(string text, string needle) =>
        (text.Length - text.Replace(needle, "").Length) / needle.Length;
}
