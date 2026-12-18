using System.Net.Http.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Closes the fix-round-1 middle-hop sensor gap: RunRepositoryTests proves
/// `cycle_number` survives a Postgres round trip from a constructed RunStep;
/// factory/tests/test_cycle_workflow.py proves record_node_step sends the
/// right number to record_step. Neither crosses the actual wire -- the JSON
/// key record_step puts in the POST body ("cycleNumber") reaching
/// CreateStepRequest.CycleNumber via ASP.NET's model binder. A rename of
/// either spelling would leave both of those suites green and silently drop
/// every cycle number in production.
/// </summary>
[Collection("Integration")]
public class RunStepCycleNumberBindingTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly IRunRepository _runRepo = fixture.GetService<IRunRepository>();

    private async Task<Guid> CreateRunAsync()
    {
        var taskResponse = await _client.PostAsJsonAsync("/api/tasks", new
        {
            Description = "cycle number wire-format test",
            Repo = $"test/repo-{Guid.NewGuid():N}",
            LoopRef = "sf-acceptance@4",
        });
        taskResponse.EnsureSuccessStatusCode();
        var task = (await taskResponse.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
        return await TestRunSeed.InsertRunAsync(fixture.GetService<NpgsqlDataSource>(), task.Id);
    }

    [Fact]
    public async Task CreateStep_BindsCycleNumberFromTheWireKeyPythonSends()
    {
        var runId = await CreateRunAsync();

        var response = await _client.PostAsJsonAsync($"/api/runs/{runId}/steps", new
        {
            nodeName = "coder",
            status = "running",
            cycleNumber = 2,
        });

        response.EnsureSuccessStatusCode();
        var steps = await _runRepo.ListStepsAsync(runId);
        Assert.Equal(2, steps.Single().CycleNumber);
    }

    [Fact]
    public async Task CreateStep_LeavesCycleNumberNullWhenTheWireBodyOmitsIt()
    {
        var runId = await CreateRunAsync();

        var response = await _client.PostAsJsonAsync($"/api/runs/{runId}/steps", new
        {
            nodeName = "coder",
            status = "running",
        });

        response.EnsureSuccessStatusCode();
        var steps = await _runRepo.ListStepsAsync(runId);
        Assert.Null(steps.Single().CycleNumber);
    }
}
