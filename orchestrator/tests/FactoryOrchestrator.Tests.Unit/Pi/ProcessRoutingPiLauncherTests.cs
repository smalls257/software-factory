using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Pi;

public sealed class ProcessRoutingPiLauncherTests
{
    private readonly FakePiProcessLauncher _fallbackPiLauncher = new();
    private readonly FakePiProcessLauncher _hostCliLauncher = new();
    private readonly IFactorySettingsRepository _settings = Substitute.For<IFactorySettingsRepository>();
    private readonly ProcessRoutingPiLauncher _sut;

    public ProcessRoutingPiLauncherTests()
    {
        _sut = new ProcessRoutingPiLauncher(
            _fallbackPiLauncher,
            _hostCliLauncher,
            _settings,
            NullLogger<ProcessRoutingPiLauncher>.Instance);
    }

    [Theory]
    [InlineData("acme-cli")]
    [InlineData("acme_cli")]
    [InlineData("local_cli")]
    [InlineData("LOCAL_CLI")]
    public async Task LaunchAsync_RoutesExplicitHostCliProviders_ToHostBridgeEvenWhenSettingDisabled(string provider)
    {
        _settings.GetAsync(ProcessRoutingPiLauncher.UseLocalForChatKey, Arg.Any<CancellationToken>())
            .Returns("false");
        _settings.GetAsync(ProcessRoutingPiLauncher.HostCliProvidersKey, Arg.Any<CancellationToken>())
            .Returns("acme-cli, ACME_CLI");

        await _sut.LaunchAsync(BuildRequest(provider), CancellationToken.None);

        Assert.Single(_hostCliLauncher.Launches);
        Assert.Empty(_fallbackPiLauncher.Launches);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("acme-chat")]
    [InlineData("ACME-CHAT-2")]
    public async Task LaunchAsync_RoutesEmptyOrConfiguredChatProviders_ToHostBridgeWhenUseLocalForChatEnabled(string? provider)
    {
        _settings.GetAsync(ProcessRoutingPiLauncher.UseLocalForChatKey, Arg.Any<CancellationToken>())
            .Returns("true");
        _settings.GetAsync(ProcessRoutingPiLauncher.ChatProvidersKey, Arg.Any<CancellationToken>())
            .Returns("acme-chat,acme-chat-2");

        await _sut.LaunchAsync(BuildRequest(provider), CancellationToken.None);

        Assert.Single(_hostCliLauncher.Launches);
        Assert.Empty(_fallbackPiLauncher.Launches);
    }

    [Theory]
    [InlineData("local-llama", "false")]
    [InlineData("local-llama", "true")]
    [InlineData(null, "false")]
    [InlineData("acme-chat", "false")]
    [InlineData("anthropic", "true")]
    public async Task LaunchAsync_DelegatesNonHostProviders_ToFallbackPiLauncher(string? provider, string useLocalSetting)
    {
        _settings.GetAsync(ProcessRoutingPiLauncher.ChatProvidersKey, Arg.Any<CancellationToken>())
            .Returns("acme-chat");
        _settings.GetAsync(ProcessRoutingPiLauncher.UseLocalForChatKey, Arg.Any<CancellationToken>())
            .Returns(useLocalSetting);

        await _sut.LaunchAsync(BuildRequest(provider), CancellationToken.None);

        Assert.Single(_fallbackPiLauncher.Launches);
        Assert.Empty(_hostCliLauncher.Launches);
    }

    [Fact]
    public async Task LaunchAsync_RoutesByRoleProviderRecord_WithoutCodeKnowingTheVendor()
    {
        _settings.GetAsync(ProcessRoutingPiLauncher.HostCliProvidersKey, Arg.Any<CancellationToken>())
            .Returns("zorp-cli");
        var request = BuildRequest(null) with { RoleConfig = BuildRoleConfig("zorp-cli") };

        await _sut.LaunchAsync(request, CancellationToken.None);

        Assert.Single(_hostCliLauncher.Launches);
    }

    [Fact]
    public async Task LaunchAsync_FailsNamingProvider_WhenProviderRecordHasNoAgentProvider()
    {
        var request = BuildRequest(null) with { RoleConfig = BuildRoleConfig("  ") };

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(
            () => _sut.LaunchAsync(request, CancellationToken.None));

        Assert.Contains("prov-1", ex.Message);
        Assert.Empty(_hostCliLauncher.Launches);
        Assert.Empty(_fallbackPiLauncher.Launches);
    }

    private static AgentRoleConfig BuildRoleConfig(string agentProvider) => new(
        "intake", "Intake", "p", [], "m", 0, 60, true, [],
        new ProviderConfig("prov-1", agentProvider, []));

    private static PiLaunchRequest BuildRequest(string? provider) => new(
        ProjectId: Guid.NewGuid(),
        Role: "intake",
        SystemPrompt: "prompt",
        McpJson: "{}",
        OrchestratorUrl: "http://localhost:5085",
        Provider: provider,
        Model: null);
}
