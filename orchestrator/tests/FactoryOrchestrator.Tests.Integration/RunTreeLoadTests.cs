using System.Text.Json;
using Dapper;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// The run tree was loaded one query per node (and one more per node for its steps). It is now
// one database call. The response must not change: same nodes, same nesting, children ordered by
// started_at, every node with its steps -- checked against the old node-by-node loader, kept here
// as the oracle.
public sealed class RunTreeLoadTests(PostgresFixture pg) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task AThreeLevelTree_LoadsAsTheNodeByNodeLoaderBuiltIt()
    {
        var rootId = await SeedThreeLevelTreeAsync();
        var runs = new RunRepository(pg.DataSource);

        var tree = await runs.GetTreeAsync(rootId);

        Assert.Equal(Json(await NodeByNodeAsync(runs, rootId)), Json(tree));
        Assert.Equal(3, Depth(tree!));
    }

    // One round trip, whatever the tree's size: counted at Npgsql's own command log.
    [Fact]
    public async Task AThreeLevelTree_LoadsInOneDatabaseCall()
    {
        var rootId = await SeedThreeLevelTreeAsync();
        var commands = new CommandCounter();
        await using var counted = new NpgsqlDataSourceBuilder(pg.ConnectionString)
            .UseLoggerFactory(LoggerFactory.Create(b => b.AddProvider(commands).SetMinimumLevel(LogLevel.Debug)))
            .Build();

        await new RunRepository(counted).GetTreeAsync(rootId);

        Assert.Equal(1, commands.Executed);
    }

    // parent_run_id does not forbid a cycle. A node already on the way down is never descended
    // into again -- a self-parented root, or a cycle back through it, would otherwise recurse
    // until the stack overflowed and took the API process with it.
    [Fact]
    public async Task ASelfParentedRoot_IsALeaf()
    {
        var a = await SeedRunsAsync(1);
        await SetParentAsync(a[0], a[0]);

        var tree = await new RunRepository(pg.DataSource).GetTreeAsync(a[0]);

        Assert.Equal(a[0], tree!.Run.Id);
        Assert.Empty(tree.Children);
    }

    [Fact]
    public async Task ACycleBackThroughTheRoot_StopsAtTheRoot()
    {
        var ab = await SeedRunsAsync(2);
        await SetParentAsync(ab[1], ab[0]);
        await SetParentAsync(ab[0], ab[1]);

        var tree = await new RunRepository(pg.DataSource).GetTreeAsync(ab[0]);

        var child = Assert.Single(tree!.Children);
        Assert.Equal(ab[1], child.Run.Id);
        Assert.Empty(child.Children);
    }

    // R -> A -> B -> A cannot be stored: parent_run_id is one column, so A has one parent (R or
    // B, not both). Any cycle reachable from a tree's root therefore runs through that root
    // (covered above). What remains is a cycle beside the tree, which must not leak into it:
    // R -> C, and A <-> B on the same task, unreachable from R.
    [Fact]
    public async Task ACycleBesideTheTree_DoesNotLeakIntoIt()
    {
        var rcab = await SeedRunsAsync(4);
        await SetParentAsync(rcab[1], rcab[0]);
        await SetParentAsync(rcab[2], rcab[3]);
        await SetParentAsync(rcab[3], rcab[2]);

        var tree = await new RunRepository(pg.DataSource).GetTreeAsync(rcab[0]);

        var c = Assert.Single(tree!.Children);
        Assert.Equal(rcab[1], c.Run.Id);
        Assert.Empty(c.Children);
    }

    private async Task<List<Guid>> SeedRunsAsync(int count)
    {
        var task = await new TaskRepository(pg.DataSource).CreateAsync(new FactoryTask
        {
            Title = "t", Description = "d", Repo = "me/app", LoopRef = "sf-acceptance@4", Status = FactoryTaskStatus.Running,
        });
        var ids = new List<Guid>();
        for (var i = 0; i < count; i++)
            ids.Add(await RunAsync(task.Id, null, DateTime.UtcNow.AddMinutes(i)));
        return ids;
    }

    private async Task SetParentAsync(Guid runId, Guid parentId)
    {
        await using var conn = await pg.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync("UPDATE runs SET parent_run_id = @parentId WHERE id = @runId", new { runId, parentId });
    }

    // The loader this replaces, verbatim in behaviour: a node is GetByIdAsync (with its steps),
    // its children ListChildrenAsync (by started_at), each child loaded the same way.
    private static async Task<RunTreeNode?> NodeByNodeAsync(RunRepository runs, Guid runId)
    {
        var root = await runs.GetByIdAsync(runId);
        if (root.HasNoValue) return null;
        var subtrees = new List<RunTreeNode>();
        foreach (var child in await runs.ListChildrenAsync(runId))
            if (await NodeByNodeAsync(runs, child.Id) is { } sub) subtrees.Add(sub);
        return new RunTreeNode(root.Value, subtrees);
    }

    // root -> (first, second) by started_at; first -> grandchild. Steps on root and grandchild.
    // Inserted out of started_at order, so ordering is the loader's, not the insert's.
    private async Task<Guid> SeedThreeLevelTreeAsync()
    {
        var task = await new TaskRepository(pg.DataSource).CreateAsync(new FactoryTask
        {
            Title = "t", Description = "d", Repo = "me/app", LoopRef = "sf-acceptance@4", Status = FactoryTaskStatus.Running,
        });
        var t0 = DateTime.UtcNow.AddMinutes(-10);
        var root = await RunAsync(task.Id, null, t0);
        var second = await RunAsync(task.Id, root, t0.AddMinutes(2));
        var first = await RunAsync(task.Id, root, t0.AddMinutes(1));
        var grandchild = await RunAsync(task.Id, first, t0.AddMinutes(3));
        var runs = new RunRepository(pg.DataSource);
        await runs.AddStepAsync(new RunStep { RunId = root, NodeName = "coder", Status = "completed", CommitSha = "abc1234def5678" });
        await runs.AddStepAsync(new RunStep { RunId = grandchild, NodeName = "gate", Status = "running" });
        _ = second;
        return root;
    }

    private async Task<Guid> RunAsync(Guid taskId, Guid? parent, DateTime startedAt)
    {
        return await TestRunSeed.InsertRunAsync(pg.DataSource, taskId, parentRunId: parent, startedAt: startedAt);
    }

    private static string Json(RunTreeNode? tree) => JsonSerializer.Serialize(tree);

    private static int Depth(RunTreeNode node) => 1 + (node.Children.Count == 0 ? 0 : node.Children.Max(Depth));

    private sealed class CommandCounter : ILoggerProvider, ILogger
    {
        public int Executed;
        public ILogger CreateLogger(string categoryName) => categoryName == "Npgsql.Command" ? this : Microsoft.Extensions.Logging.Abstractions.NullLogger.Instance;
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter)
        {
            // Npgsql logs one "... execution completed" per round trip: "Command" for a single
            // statement, "Batch" for several sent together.
            if (formatter(state, exception).Contains("execution completed"))
                Interlocked.Increment(ref Executed);
        }
        public void Dispose() { }
    }
}
