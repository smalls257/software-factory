using System.Text.Json;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Api;

public class PlatformSettingsControllerTests
{
    private sealed class InMemorySettingsRepository : IFactorySettingsRepository
    {
        public Dictionary<string, string> Store { get; } = [];

        public Task<string?> GetAsync(string key, CancellationToken ct = default) =>
            Task.FromResult(Store.GetValueOrDefault(key));

        public Task SetAsync(string key, string value, CancellationToken ct = default)
        {
            Store[key] = value;
            return Task.CompletedTask;
        }

        public Task<Dictionary<string, string>> GetAllAsync(CancellationToken ct = default) =>
            Task.FromResult(new Dictionary<string, string>(Store));
    }

    [Fact]
    public async Task GetPlatform_ReturnsDocumentedDefaultsWhenSettingsAreUnset()
    {
        var repo = new InMemorySettingsRepository();
        var sut = new SettingsController(repo, NullLogger<SettingsController>.Instance);

        var ok = Assert.IsType<OkObjectResult>(await sut.GetPlatform());
        var payload = Assert.IsType<PlatformSettingsResponse>(ok.Value);

        Assert.True(payload.WritebackEnabled);
        Assert.Equal("us-east-1", payload.CloudRegion);
        Assert.Equal("", payload.OidcRoleArn);
        Assert.Equal("Docker", payload.DefaultSandboxMode);
    }

    [Fact]
    public async Task PutPlatform_PersistsAllKeysAndRoundTripsAcrossControllerInstances()
    {
        var repo = new InMemorySettingsRepository();
        var writer = new SettingsController(repo, NullLogger<SettingsController>.Instance);

        var putOk = Assert.IsType<OkObjectResult>(await writer.PutPlatform(new PlatformSettingsRequest(
            WritebackEnabled: false,
            CloudRegion: " eu-west-1 ",
            OidcRoleArn: " arn:aws:iam::123456789012:role/factory-oidc ",
            DefaultSandboxMode: " Fargate ")));
        var updated = Assert.IsType<PlatformSettingsResponse>(putOk.Value);

        Assert.False(updated.WritebackEnabled);
        Assert.Equal("eu-west-1", updated.CloudRegion);
        Assert.Equal("arn:aws:iam::123456789012:role/factory-oidc", updated.OidcRoleArn);
        Assert.Equal("Fargate", updated.DefaultSandboxMode);
        Assert.Equal("false", repo.Store[SettingsController.WritebackEnabledKey]);

        var reader = new SettingsController(repo, NullLogger<SettingsController>.Instance);
        var getOk = Assert.IsType<OkObjectResult>(await reader.GetPlatform());
        var reread = Assert.IsType<PlatformSettingsResponse>(getOk.Value);
        Assert.Equal(updated with { Engines = [] }, reread with { Engines = [] });
        Assert.Equal(updated.Engines, reread.Engines);
    }

    [Fact]
    public async Task AgentContainerConcurrency_PersistsAcrossRestartAndFallsBackToOptionsWhenUnset()
    {
        var repo = new InMemorySettingsRepository();
        var sessionFactory = Substitute.For<ITerminalSessionFactory>();
        sessionFactory.ListAgentContainers().Returns([]);

        var initial = new AgentContainersController(
            sessionFactory,
            Options.Create(new PiConversationOptions { MaxConcurrentAgentContainers = 5 }),
            repo,
            NullLogger<AgentContainersController>.Instance);

        var fallbackOk = Assert.IsType<OkObjectResult>(await initial.GetSettings());
        Assert.Equal(5, ReadMaxConcurrent(fallbackOk.Value));

        Assert.IsType<BadRequestObjectResult>(await initial.UpdateSettings(new AgentContainerSettings(-1)));

        var updatedOk = Assert.IsType<OkObjectResult>(await initial.UpdateSettings(new AgentContainerSettings(12)));
        Assert.Equal(12, ReadMaxConcurrent(updatedOk.Value));
        Assert.Equal("12", repo.Store[AgentContainersController.MaxConcurrentKey]);

        // Simulate process restart with fresh PiConversationOptions reset to default 5.
        var restartedOpts = new PiConversationOptions { MaxConcurrentAgentContainers = 5 };
        var afterRestart = new AgentContainersController(
            sessionFactory,
            Options.Create(restartedOpts),
            repo,
            NullLogger<AgentContainersController>.Instance);

        await afterRestart.List();
        Assert.Equal(12, restartedOpts.MaxConcurrentAgentContainers);

        var afterRestartSettings = Assert.IsType<OkObjectResult>(await afterRestart.GetSettings());
        Assert.Equal(12, ReadMaxConcurrent(afterRestartSettings.Value));
    }

    private static int ReadMaxConcurrent(object? value)
    {
        using var doc = JsonDocument.Parse(JsonSerializer.Serialize(value));
        return doc.RootElement.GetProperty("max_concurrent_agent_containers").GetInt32();
    }
}
