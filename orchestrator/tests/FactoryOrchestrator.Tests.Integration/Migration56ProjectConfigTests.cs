using System.Text.Json;
using Dapper;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class Migration56ProjectConfigTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    static Migration56ProjectConfigTests()
    {
        DapperSetup.Configure();
    }

    [Fact]
    public async Task Migration56_AddsDefaultLoopRefAndJsonbConfigColumnsToProjects()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var columns = (await conn.QueryAsync<(string ColumnName, string DataType, string IsNullable)>("""
            SELECT column_name, data_type, is_nullable
            FROM information_schema.columns
            WHERE table_name = 'projects'
              AND column_name IN ('default_loop_ref', 'slot_overrides_json', 'intake_filter_json')
            """)).ToDictionary(col => col.ColumnName, col => (col.DataType, col.IsNullable));

        Assert.Equal(("text", "YES"), columns["default_loop_ref"]);
        Assert.Equal(("jsonb", "NO"), columns["slot_overrides_json"]);
        Assert.Equal(("jsonb", "NO"), columns["intake_filter_json"]);
    }

    [Fact]
    public async Task UpdateConfig_RoundTripsTypedConfigAcrossGetByIdGetByNameAndList()
    {
        var repo = new ProjectRepository(fx.DataSource);
        var created = await repo.CreateAsync(new Project { Name = $"ConfigRoundTrip_{Guid.NewGuid():N}", Description = "default config seed" });
        AssertDefaultConfig((await repo.GetByIdAsync(created.Id)).Value);

        var expectedOverrides = new Dictionary<string, object?>
        {
            ["coder_model"] = "sonnet", ["max_cycles"] = 4, ["strict_mode"] = true,
        };
        await repo.UpdateConfigAsync(created.Id, "delivery_pipeline@1", expectedOverrides, BuildSampleFilter(), "SF", defaultEngine: null);

        AssertUpdatedConfig((await repo.GetByIdAsync(created.Id)).Value);
        AssertUpdatedConfig((await repo.GetByNameAsync(created.Name)).Value);
        AssertUpdatedConfig((await repo.ListAsync()).Single(project => project.Id == created.Id));
    }

    [Fact]
    public async Task CreateAsync_PersistsInitialConfigFieldsWithoutJsonElementLeakage()
    {
        var repo = new ProjectRepository(fx.DataSource);
        var created = await repo.CreateAsync(BuildSeededProject());
        var fetched = (await repo.GetByIdAsync(created.Id)).Value;

        Assert.Equal("ENG", fetched.JiraProjectKey);
        Assert.Equal("delivery_pipeline@2", fetched.DefaultLoopRef);
        Assert.Equal("opus", Assert.IsType<string>(fetched.SlotOverrides["reviewer_model"]));
        Assert.Equal(1.5d, Assert.IsType<double>(fetched.SlotOverrides["budget_usd"]));
        Assert.Equal(false, Assert.IsType<bool>(fetched.SlotOverrides["auto_merge"]));
        Assert.All(fetched.SlotOverrides.Values, entry => Assert.IsNotType<JsonElement>(entry));
        AssertSampleFilter(fetched.IntakeFilter);
    }

    private static Project BuildSeededProject() => new()
    {
        Name = $"ConfigOnCreate_{Guid.NewGuid():N}",
        Description = "seeded with explicit config",
        JiraProjectKey = "ENG",
        DefaultLoopRef = "delivery_pipeline@2",
        SlotOverrides = new Dictionary<string, object?>
        {
            ["reviewer_model"] = "opus", ["budget_usd"] = 1.5d, ["auto_merge"] = false,
        },
        IntakeFilter = BuildSampleFilter(),
    };

    private static JiraIntakeFilter BuildSampleFilter() => new()
    {
        IssueTypes = ["Story", "Sub-task"],
        Statuses = ["Ready for Dev", "In Triage"],
        IncludeLabels = ["factory-ready"],
        ExcludeLabels = ["blocked", "do-not-run"],
        ParentEpic = "SF-100",
        IntakeMode = "auto_run",
    };

    private static void AssertDefaultConfig(Project project)
    {
        Assert.Null(project.DefaultLoopRef);
        Assert.Empty(project.SlotOverrides);
        Assert.Empty(project.IntakeFilter.IssueTypes);
        Assert.Empty(project.IntakeFilter.Statuses);
        Assert.Empty(project.IntakeFilter.IncludeLabels);
        Assert.Empty(project.IntakeFilter.ExcludeLabels);
        Assert.Null(project.IntakeFilter.ParentEpic);
        Assert.Equal("manual_queue", project.IntakeFilter.IntakeMode);
    }

    private static void AssertUpdatedConfig(Project project)
    {
        Assert.Equal("delivery_pipeline@1", project.DefaultLoopRef);
        Assert.Equal("SF", project.JiraProjectKey);
        Assert.Equal("sonnet", Assert.IsType<string>(project.SlotOverrides["coder_model"]));
        Assert.Equal(4L, Assert.IsType<long>(project.SlotOverrides["max_cycles"]));
        Assert.Equal(true, Assert.IsType<bool>(project.SlotOverrides["strict_mode"]));
        Assert.All(project.SlotOverrides.Values, entry => Assert.IsNotType<JsonElement>(entry));
        AssertSampleFilter(project.IntakeFilter);
    }

    private static void AssertSampleFilter(JiraIntakeFilter filter)
    {
        Assert.Equal(["Story", "Sub-task"], filter.IssueTypes);
        Assert.Equal(["Ready for Dev", "In Triage"], filter.Statuses);
        Assert.Equal(["factory-ready"], filter.IncludeLabels);
        Assert.Equal(["blocked", "do-not-run"], filter.ExcludeLabels);
        Assert.Equal("SF-100", filter.ParentEpic);
        Assert.Equal("auto_run", filter.IntakeMode);
    }
}
