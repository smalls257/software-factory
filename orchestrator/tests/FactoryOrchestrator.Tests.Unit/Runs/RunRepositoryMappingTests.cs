using System.Data;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.RegularExpressions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;

namespace FactoryOrchestrator.Tests.Unit.Runs;

/// The runs.status vocabulary and the run_cycles / runs column lists are the places a SQL change
/// and a Core record can silently drift apart; these pin them without a database.
public class RunRepositoryMappingTests
{
    public RunRepositoryMappingTests()
    {
        DefaultTypeMap.MatchNamesWithUnderscores = true;
        RuntimeHelpers.RunClassConstructor(typeof(RunRepository).TypeHandle);
    }

    [Theory]
    [InlineData("queued", RunStatus.Queued)]
    [InlineData("running", RunStatus.Running)]
    [InlineData("waiting_gate", RunStatus.WaitingGate)]
    [InlineData("completed", RunStatus.Completed)]
    [InlineData("failed", RunStatus.Failed)]
    [InlineData("cancelled", RunStatus.Cancelled)]
    public void A_runs_row_hydrates_its_wire_status_through_the_column_projection(string wire, RunStatus expected)
    {
        // Mirrors RunColumns: CASE r.status WHEN 'waiting_gate' THEN 'WaitingGate' ELSE r.status END.
        var projected = wire == "waiting_gate" ? "WaitingGate" : wire;
        Assert.Contains("WHEN 'waiting_gate' THEN 'WaitingGate'", RunRepository.RunColumns);

        var table = new DataTable();
        table.Columns.Add("id", typeof(Guid));
        table.Columns.Add("task_id", typeof(Guid));
        table.Columns.Add("status", typeof(string));
        table.Rows.Add(Guid.NewGuid(), Guid.NewGuid(), projected);

        var run = table.CreateDataReader().Parse<Run>().Single();

        Assert.Equal(expected, run.Status);
    }

    [Fact]
    public void A_runs_row_hydrates_its_kept_sandbox_columns_through_the_column_projection()
    {
        var expiry = new DateTimeOffset(2026, 12, 18, 14, 30, 0, TimeSpan.Zero);
        Assert.Contains("r.kept_sandbox_name", RunRepository.RunColumns);
        Assert.Contains("r.kept_sandbox_expires_at", RunRepository.RunColumns);

        var table = new DataTable();
        table.Columns.Add("id", typeof(Guid));
        table.Columns.Add("task_id", typeof(Guid));
        table.Columns.Add("kept_sandbox_name", typeof(string));
        table.Columns.Add("kept_sandbox_expires_at", typeof(DateTimeOffset));
        table.Rows.Add(Guid.NewGuid(), Guid.NewGuid(), "octo-factory-abc123", expiry);

        var run = table.CreateDataReader().Parse<Run>().Single();

        Assert.Equal("octo-factory-abc123", run.KeptSandboxName);
        Assert.Equal(expiry, run.KeptSandboxExpiresAt);
    }

    [Fact]
    public void RunColumns_covers_every_scalar_property_of_Run()
    {
        var scalarColumns = typeof(Run).GetProperties()
            .Where(p => p.Name is not (nameof(Run.Task) or nameof(Run.Steps)))
            .Select(p => Regex.Replace(p.Name, "(?<!^)([A-Z])", "_$1").ToLowerInvariant());

        foreach (var column in scalarColumns)
            Assert.Contains(column, RunRepository.RunColumns);
    }

    [Fact]
    public void Every_status_round_trips_through_the_handler_and_wire_vocabulary()
    {
        var handler = new RunStatusTypeHandler();
        foreach (var status in Enum.GetValues<RunStatus>())
            Assert.Equal(status, handler.Parse(RunStatusWire.ToWire(status)));
    }

    [Fact]
    public void The_cycle_select_lists_the_run_cycle_constructor_parameters_in_order()
    {
        var aliases = Regex.Matches(RunRepository.CyclesSql, @"\bAS (\w+)").Select(m => m.Groups[1].Value);
        var parameters = typeof(RunCycle).GetConstructors().Single().GetParameters().Select(p => p.Name);

        Assert.Equal(parameters, aliases, StringComparer.OrdinalIgnoreCase);
    }

    [Fact]
    public void A_cycle_row_hydrates_through_the_record_constructor_including_the_lease()
    {
        var token = Guid.NewGuid();
        var table = CycleTable();
        table.Rows.Add(Guid.NewGuid(), 2, "running", null, null, null, null, null, 0, DateTime.UtcNow, null,
            "coder", "{\"x\":1}", "[\"plan\"]", "worker-7", token, DateTime.UtcNow.AddMinutes(1), 3);

        var cycle = table.CreateDataReader().Parse<RunCycle>().Single();

        Assert.Equal(("worker-7", token, 3, "coder"), (cycle.LeaseOwner, cycle.LeaseToken, cycle.LeaseAttempts, cycle.CurrentNodeId));
        Assert.Equal("[\"plan\"]", cycle.NodeSequence);
    }

    [Fact]
    public void The_lease_token_never_reaches_an_api_response()
    {
        var cycle = new RunCycle(Guid.NewGuid(), 0, "running", null, null, null, null, null, 0, DateTime.UtcNow, null,
            null, null, "[]", "worker", Guid.NewGuid(), DateTime.UtcNow, 1);

        var json = JsonSerializer.Serialize(cycle);

        Assert.DoesNotContain("LeaseToken", json, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void BuildPagedQueryParameters_binds_project_loop_prefix_and_search_against_schema_columns()
    {
        var projectId = Guid.NewGuid();
        var taskId = Guid.NewGuid();

        var (whereSql, parameters) = RunRepository.BuildPagedQueryParameters(
            taskId, RunStatus.Failed, 50, 25, projectId, " prod_observer ", " gateway ");

        Assert.Contains("t.project_id = @ProjectId", whereSql);
        Assert.Contains("(t.loop_ref = @LoopRef OR t.loop_ref LIKE @LoopPrefix)", whereSql);
        Assert.Contains("r.failure_reason::text", whereSql);
        Assert.Contains("t.source_branch", whereSql);
        Assert.Contains("t.title", whereSql);
        Assert.Contains("t.description", whereSql);
        Assert.DoesNotContain("r.loop_ref", whereSql);
        Assert.DoesNotContain("r.branch", whereSql);
        Assert.Equal(projectId, parameters.Get<Guid>("ProjectId"));
        Assert.Equal("prod_observer", parameters.Get<string>("LoopRef"));
        Assert.Equal("prod_observer@%", parameters.Get<string>("LoopPrefix"));
        Assert.Equal("%gateway%", parameters.Get<string>("SearchPattern"));
        Assert.Equal("failed", parameters.Get<string>("Status"));
    }

    [Fact]
    public void Analytics_run_filters_classify_structured_failure_reason_as_failed_and_exclude_cancelled_from_completed()
    {
        Assert.Contains($"status = '{RunStatusWire.ToWire(RunStatus.Completed)}'", AnalyticsRepository.CompletedRunFilter);
        Assert.Contains("failure_reason IS NULL", AnalyticsRepository.CompletedRunFilter);
        Assert.Contains(
            $"status NOT IN ('{RunStatusWire.ToWire(RunStatus.Failed)}', '{RunStatusWire.ToWire(RunStatus.Cancelled)}')",
            AnalyticsRepository.CompletedRunFilter);

        Assert.Contains($"status = '{RunStatusWire.ToWire(RunStatus.Failed)}'", AnalyticsRepository.FailedRunFilter);
        Assert.Contains("error IS NOT NULL", AnalyticsRepository.FailedRunFilter);
        Assert.Contains("failure_reason IS NOT NULL", AnalyticsRepository.FailedRunFilter);
    }

    private static DataTable CycleTable()
    {
        var table = new DataTable();
        (string Name, Type Type)[] columns =
        [
            ("RunId", typeof(Guid)), ("CycleNumber", typeof(int)), ("Status", typeof(string)),
            ("TerminationReason", typeof(string)), ("Error", typeof(string)), ("TerminalNode", typeof(string)),
            ("ConvergenceMetric", typeof(string)), ("ConvergenceValue", typeof(double)), ("DroppedEvents", typeof(int)),
            ("StartedAt", typeof(DateTime)), ("CompletedAt", typeof(DateTime)), ("CurrentNodeId", typeof(string)),
            ("StateJson", typeof(string)), ("NodeSequence", typeof(string)), ("LeaseOwner", typeof(string)),
            ("LeaseToken", typeof(Guid)), ("LeaseExpiresAt", typeof(DateTime)), ("LeaseAttempts", typeof(int)),
        ];
        foreach (var (name, type) in columns) table.Columns.Add(name, type);
        return table;
    }
}
