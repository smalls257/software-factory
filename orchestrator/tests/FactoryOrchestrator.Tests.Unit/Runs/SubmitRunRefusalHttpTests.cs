using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Tests.Unit.Runs;

/// What a caller of POST /api/runs (and the GitHub and Jira run endpoints, which share the
/// mapper) is told when the pin cut does not produce a pin: the status and the store's reason.
public class SubmitRunRefusalHttpTests
{
    private const string Loop = "test_live_check@1";
    private const string Reason =
        "unresolved ref: agent 'test_live_skill_agent' declares no model; set model_binding.model on the agent";
    private readonly KnownLoopsPinResolver _pins = new();
    private readonly InMemoryRuns _runs = new();
    private readonly InMemorySubmittedTasks _tasks = new();

    private async Task<ObjectResult> SubmitAsync()
    {
        var project = new Project { Id = Guid.NewGuid(), Name = "acme" };
        var handler = SubmitRunHandlerFactory.Create(
            RepositoryStubs.ProjectsByName(project), _tasks, _pins, new InMemoryRunControl(_runs), _runs);
        var result = await handler.HandleAsync(new SubmitRunRequest("acme", null, "ship it", "o/r", Loop), CancellationToken.None);
        Assert.True(result.IsFailure);
        return SubmitRunErrorHttpMapper.ToActionResult(result.Error);
    }

    private static string DetailOf(ObjectResult response) =>
        (string)response.Value!.GetType().GetProperty("detail")!.GetValue(response.Value)!;

    [Fact]
    public async Task A_pin_the_store_refused_is_422_carrying_the_stores_reason()
    {
        _pins.Throw(new PinUnresolvedException(Reason));

        var response = await SubmitAsync();

        Assert.Equal(422, response.StatusCode);
        Assert.Equal($"loop {Loop} did not resolve to a pin: {Reason}", DetailOf(response));
    }

    [Fact]
    public async Task A_loop_the_store_does_not_have_is_404_and_says_not_found()
    {
        _pins.Throw(new PinLoopNotFoundException("Loop 'local/test_live_check@1' not found"));

        var response = await SubmitAsync();

        Assert.Equal(404, response.StatusCode);
        Assert.Equal($"loop {Loop} not found: Loop 'local/test_live_check@1' not found", DetailOf(response));
    }

    [Fact]
    public async Task An_unreachable_pin_store_is_503_with_its_reason_not_a_refusal()
    {
        _pins.Throw(new PinStoreUnavailableException("context-service /pins unreachable: connection refused"));

        var response = await SubmitAsync();

        Assert.Equal(503, response.StatusCode);
        Assert.Equal($"pin store unavailable for loop {Loop}: context-service /pins unreachable: connection refused", DetailOf(response));
    }

    [Fact]
    public async Task A_refused_pin_leaves_no_task_behind()
    {
        _pins.Throw(new PinUnresolvedException(Reason));

        await SubmitAsync();

        Assert.Empty(_tasks.Committed);
    }
}
