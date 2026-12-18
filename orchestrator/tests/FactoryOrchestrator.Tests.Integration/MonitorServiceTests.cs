using System.Net.Http.Json;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Testcontainers.PostgreSql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Separate fixture with Monitor timeout set to 0 minutes so any running run is
/// immediately eligible for recovery. Kept isolated so it doesn't interfere with
/// the E2E tests that rely on runs completing via events.
/// </summary>
public sealed class MonitorFixture : IAsyncLifetime
{
    private readonly PostgreSqlContainer _postgres = new PostgreSqlBuilder()
        .WithDatabase("factory_monitor")
        .WithUsername("postgres")
        .WithPassword("postgres")
        .Build();

    public WebApplicationFactory<Program> Factory { get; private set; } = null!;

    /// <summary>HttpClient pre-loaded with the test API key for auth-gated endpoints.</summary>
    public HttpClient CreateAuthenticatedClient()
    {
        var client = Factory.CreateClient();
        client.DefaultRequestHeaders.Add("X-Api-Key", TestHostDefaults.ApiKey);
        return client;
    }

    public async Task InitializeAsync()
    {
        await _postgres.StartAsync();

        Factory = new WebApplicationFactory<Program>()
            .WithWebHostBuilder(builder =>
            {
                builder.ApplyCoreSettings(_postgres.GetConnectionString())
                       .ApplyPlaceholders();
                builder.UseSetting("Scheduler:PollingIntervalSeconds", "1"); // run frequently so it picks up the task after creation
                builder.UseSetting("Scheduler:MaxConcurrency", "4");
                builder.UseSetting("Monitor:LeaseRecoveryIntervalSeconds", "1");
                builder.UseSetting("Monitor:GateCheckIntervalSeconds", "1");

                builder.ConfigureTestServices(services =>
                {
                    var wfDesc = services.SingleOrDefault(d => d.ServiceType == typeof(ITaskRunStarter));
                    if (wfDesc is not null) services.Remove(wfDesc);
                    services.AddSingleton<FakeTaskRunStarter>();
                    services.AddSingleton<ITaskRunStarter>(sp => sp.GetRequiredService<FakeTaskRunStarter>());

                    var pinResolverDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IPinResolver));
                    if (pinResolverDesc is not null) services.Remove(pinResolverDesc);
                    services.AddSingleton<IPinResolver>(new StubPinResolver());

                    var pinSourceDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IPinSource));
                    if (pinSourceDesc is not null) services.Remove(pinSourceDesc);
                    services.AddSingleton<IPinSource, StubPinSource>();

                    // See OrchestratorFixture: SchedulerService and EventProcessorService both
                    // run in their own process in production (fbf645dd/cbbbc147) and Program.cs
                    // no longer hosts either, so without this the queued task below never leaves
                    // Queued and the stuck-run scenario this test exists to exercise can never
                    // occur.
                    services.AddHostedService<FactoryOrchestrator.Scheduler.SchedulerService>();
                    services.AddHostedService<FactoryOrchestrator.Scheduler.EventProcessorService>();

                    // See OrchestratorFixture: AgentContainerStalenessSweeper resolves this
                    // transitively at host startup and the real source reads env vars that
                    // aren't set in test environments.
                    var gitHubCredsDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IGitHubAppCredentialSource));
                    if (gitHubCredsDesc != null) services.Remove(gitHubCredsDesc);
                    services.AddSingleton<IGitHubAppCredentialSource, FakeGitHubAppCredentialSource>();
                });
            });

        _ = Factory.CreateClient();
    }

    public async Task DisposeAsync()
    {
        Factory.Dispose();
        await _postgres.DisposeAsync();
    }
}

[Collection("Monitor")]
public class MonitorServiceTests(MonitorFixture fixture)
    : IClassFixture<MonitorFixture>, IAsyncLifetime
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();
    private readonly FakeTaskRunStarter _executor =
        fixture.Factory.Services.GetRequiredService<FakeTaskRunStarter>();

    public Task InitializeAsync() { _executor.ClearBehaviors(); return Task.CompletedTask; }
    public Task DisposeAsync() => Task.CompletedTask;

    private static string UniqueRepo() => $"test/repo-{Guid.NewGuid():N}";

    private async Task<FactoryTask> CreateTaskAsync()
    {
        var response = await _client.PostAsJsonAsync("/api/tasks", new
        {
            Description = "stuck run test",
            Repo = UniqueRepo(),
            LoopRef = "sf-acceptance@4",
        });
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
    }

    private async Task<FactoryTask> PollTaskAsync(

        Guid id, Func<FactoryTask, bool> until, int maxAttempts = 40, int delayMs = 250)
    {
        for (var i = 0; i < maxAttempts; i++)
        {
            await Task.Delay(delayMs);
            var r = await _client.GetAsync($"/api/tasks/{id}");
            var t = (await r.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
            if (until(t)) return t;
        }
        var final = await _client.GetAsync($"/api/tasks/{id}");
        return (await final.Content.ReadFromJsonAsync<FactoryTask>(TestJson.Options))!;
    }

    // This host runs with Scheduler:UseTemporal=false, so run status is field-derived: an open
    // run's liveness cannot be known, and the monitor (timeout 0, every second) refuses to close
    // it rather than guess -- a guess that would also beat the run's real end. Several cycles
    // later the run is still open and its task still Running. (Supersedes #90's recovery.)
    [Fact]
    public async Task StuckRun_UnderFieldDerivedStatus_IsNotSwept()
    {
        _executor.Enqueue(new RunBehavior(NeverComplete: true));

        var task = await CreateTaskAsync();
        var running = await PollTaskAsync(task.Id, t => t.Status == FactoryTaskStatus.Running, maxAttempts: 20, delayMs: 250);
        Assert.Equal(FactoryTaskStatus.Running, running.Status);
        await Task.Delay(TimeSpan.FromSeconds(4));

        Assert.Equal(FactoryTaskStatus.Running, (await PollTaskAsync(task.Id, _ => true, maxAttempts: 1, delayMs: 0)).Status);
        var runsResponse = await _client.GetAsync($"/api/runs?taskId={task.Id}");
        var runs = (await runsResponse.Content.ReadFromJsonAsync<PagedRuns>(TestJson.Options))!;
        var run = Assert.Single(runs.Items);
        Assert.Null(run.CompletedAt);
        Assert.Null(run.TerminationReason);
    }
}
