using System.Net.Http.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Closes the fix-round-1 controller-boundary gap the task-5 report
/// disclosed and the reviewer independently reproduced: reverting
/// `step.Output = request.Output;` back to `step.Output = null;` in
/// RunsController.UpdateStep left the integration suite byte-identical to
/// baseline (214 passed / 7 pre-existing-unrelated failures). RunRepository
/// tests (UpdateStepAsync_PersistsOutput) prove the SQL preserves output
/// given a RunStep object already carrying it -- they never go through the
/// controller, so a dropped or renamed UpdateStepRequest.Output ->
/// step.Output binding would ship silently. Mirrors
/// RunStepCycleNumberBindingTests.cs's shape for the identical class of
/// defect on the PATCH side.
/// </summary>
[Collection("Integration")]
public class RunStepOutputBindingTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly IRunRepository _runRepo = fixture.GetService<IRunRepository>();

    private async Task<Guid> CreateRunAsync()
    {
        var taskResponse = await _client.PostAsJsonAsync("/api/tasks", new
        {
            Description = "step output wire-format test",
            Repo = $"test/repo-{Guid.NewGuid():N}",
            LoopRef = "sf-acceptance@4",
        });
        taskResponse.EnsureSuccessStatusCode();
        var task = (await taskResponse.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
        return await TestRunSeed.InsertRunAsync(fixture.GetService<NpgsqlDataSource>(), task.Id);
    }

    [Fact]
    public async Task UpdateStep_BindsOutputFromTheWireKeyPythonSends()
    {
        var runId = await CreateRunAsync();
        var createResponse = await _client.PostAsJsonAsync($"/api/runs/{runId}/steps", new
        {
            nodeName = "coder",
            status = "running",
        });
        createResponse.EnsureSuccessStatusCode();
        var stepId = (await _runRepo.ListStepsAsync(runId)).Single().Id;

        var response = await _client.PatchAsJsonAsync($"/api/runs/{runId}/steps/{stepId}", new
        {
            status = "completed",
            output = "CONTROLLER-BINDING-STEP-OUTPUT-a12e",
        });

        response.EnsureSuccessStatusCode();
        var stepMaybe = await _runRepo.GetStepAsync(stepId, CancellationToken.None);
        Assert.True(stepMaybe.HasValue);
        Assert.Equal("CONTROLLER-BINDING-STEP-OUTPUT-a12e", stepMaybe.Value.Output);
    }
}
