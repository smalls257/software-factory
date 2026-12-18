using System.Net.Http.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// GET /api/runs/{id}/cycles is the missing read half of the cycle-observability
/// workstream: run_cycles was write-only from the outside (populated only by
/// LoopRunWorkflow.RecordCycleAsync, verified only via psql). Proves the endpoint
/// surfaces real persisted rows, not just a 200.
/// </summary>
[Collection("Integration")]
public class RunCyclesEndpointTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly IRunRepository _runRepo = fixture.GetService<IRunRepository>();

    private async Task<Guid> CreateRunAsync()
    {
        var taskResponse = await _client.PostAsJsonAsync("/api/tasks", new
        {
            Description = "cycle read-path test",
            Repo = $"test/repo-{Guid.NewGuid():N}",
            LoopRef = "sf-acceptance@4",
        });
        taskResponse.EnsureSuccessStatusCode();
        var task = (await taskResponse.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
        return await TestRunSeed.InsertRunAsync(fixture.GetService<NpgsqlDataSource>(), task.Id);
    }

    [Fact]
    public async Task GetCycles_ReturnsEachRecordedCycleForTheRun()
    {
        var runId = await CreateRunAsync();
        var ds = fixture.GetService<NpgsqlDataSource>();
        await TestRunSeed.UpsertCycleAsync(ds, new RunCycle(
            runId, CycleNumber: 1, Status: "ok", TerminationReason: "converged:diff_lines",
            Error: null, TerminalNode: "coder", ConvergenceMetric: "diff_lines", ConvergenceValue: 0.0,
            DroppedEvents: 0, StartedAt: DateTime.UtcNow, CompletedAt: DateTime.UtcNow,
            CurrentNodeId: null, StateJson: "{}", NodeSequence: "[]", LeaseOwner: null, LeaseToken: null, LeaseExpiresAt: null, LeaseAttempts: 0));
        await TestRunSeed.UpsertCycleAsync(ds, new RunCycle(
            runId, CycleNumber: 2, Status: "failed", TerminationReason: "max_cycles_reached",
            Error: "gate rejected", TerminalNode: "reviewer", ConvergenceMetric: null, ConvergenceValue: null,
            DroppedEvents: 1, StartedAt: DateTime.UtcNow, CompletedAt: null,
            CurrentNodeId: null, StateJson: "{}", NodeSequence: "[]", LeaseOwner: null, LeaseToken: null, LeaseExpiresAt: null, LeaseAttempts: 0));

        var response = await _client.GetAsync($"/api/runs/{runId}/cycles");

        response.EnsureSuccessStatusCode();
        var cycles = (await response.Content.ReadFromJsonAsync<List<RunCycle>>(TestJson.Options))!;
        Assert.Equal(2, cycles.Count);

        var firstCycle = cycles.Single(c => c.CycleNumber == 1);
        Assert.Equal("ok", firstCycle.Status);
        Assert.Equal("converged:diff_lines", firstCycle.TerminationReason);

        var secondCycle = cycles.Single(c => c.CycleNumber == 2);
        Assert.Equal("failed", secondCycle.Status);
        Assert.Equal("max_cycles_reached", secondCycle.TerminationReason);
    }
}
