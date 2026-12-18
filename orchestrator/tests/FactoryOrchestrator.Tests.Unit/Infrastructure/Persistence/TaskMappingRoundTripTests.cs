using System.Data;
using Dapper;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.Extensions.DependencyInjection;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure.Persistence;

/// <summary>
/// DapperSetup.Configure() flips a process-wide static (DefaultTypeMap.MatchNamesWithUnderscores)
/// that every host must set before its first Dapper query, or snake_case columns such as
/// repo_url/project_id map to nothing and Dapper silently leaves the CLR default in place —
/// no exception, no log, just a task that looks like it has no project or repo URL. This test
/// drives the fix through the same code path every host uses to register its Postgres data
/// source, so a host can no longer wire up repositories without also configuring Dapper.
/// </summary>
public class TaskMappingRoundTripTests
{
    [Fact]
    public void AddFactoryDataSource_ConfiguresMappingSoSnakeCaseColumnsSurviveRoundTrip()
    {
        var services = new ServiceCollection();
        services.AddFactoryDataSource("Host=localhost;Database=unused-in-this-test");

        var expectedRepoUrl = "https://github.com/example-org/health-api";
        var expectedProjectId = Guid.NewGuid();
        using var reader = BuildQueuedTaskReader(expectedRepoUrl, expectedProjectId);

        var task = SqlMapper.Parse<FactoryTask>(reader).Single();

        Assert.Equal(expectedRepoUrl, task.RepoUrl);
        Assert.Equal(expectedProjectId, task.ProjectId);
        Assert.Equal("sf-acceptance@4", task.LoopRef);
        Assert.Equal("{\"a\":1}", task.LoopParamsJson);
    }

    // Mirrors the "SELECT t.*" column set TaskRepository.GetQueuedUnblockedAsync maps into
    // FactoryTask — a fabricated in-memory reader, not a live connection, so the test still
    // passes the Airplane Test.
    private static IDataReader BuildQueuedTaskReader(string repoUrl, Guid projectId)
    {
        var table = new DataTable();
        table.Columns.Add("id", typeof(Guid));
        table.Columns.Add("repo", typeof(string));
        table.Columns.Add("loop_ref", typeof(string));
        table.Columns.Add("LoopParamsJson", typeof(string));
        table.Columns.Add("description", typeof(string));
        table.Columns.Add("status", typeof(string));
        table.Columns.Add("repo_url", typeof(string));
        table.Columns.Add("project_id", typeof(Guid));
        table.Rows.Add(Guid.NewGuid(), "example-org/health-api", "sf-acceptance@4", "{\"a\":1}", "seed task", "Queued", repoUrl, projectId);
        return table.CreateDataReader();
    }
}
