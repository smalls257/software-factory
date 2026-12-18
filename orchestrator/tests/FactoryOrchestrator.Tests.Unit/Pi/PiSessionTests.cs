using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Pi;

public sealed class PiSessionTests
{
    [Fact]
    public async Task SendAsync_WritesPromptCommand_AndStreamsTokensToCallback()
    {
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None);

        var handle = launcher.Handles.Single();
        handle.EnqueueStdoutLine("""{"type":"text_delta","text":"hello "}""");
        handle.EnqueueStdoutLine("""{"type":"text_delta","text":"world"}""");
        handle.EnqueueStdoutLine("""{"type":"done"}""");

        var tokens = new List<string>();
        await session.SendAsync("hi", t => { tokens.Add(t); return Task.CompletedTask; }, CancellationToken.None);

        Assert.Single(launcher.Launches);
        Assert.Contains("\"type\":\"prompt\"", handle.StdinSoFar);
        Assert.Contains("\"message\":\"hi\"", handle.StdinSoFar);
        Assert.Equal(["hello ", "world"], tokens);
    }

    [Fact]
    public async Task SendAsync_Throws_WithTheProcesssOwnError_WhenItDiesMidTurn()
    {
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None);
        launcher.Handles[0].EnqueueStdoutLine("""{"type":"text_delta","text":"partial"}""");
        launcher.Handles[0].RecentErrorOutput = "No models available.";

        var error = await Assert.ThrowsAsync<InvalidOperationException>(
            () => session.SendAsync("hi", null, CancellationToken.None));

        Assert.Contains("No models available.", error.Message);
        Assert.False(session.IsUsable);
    }

    [Fact]
    public async Task Pool_StartsANewProcess_AfterTheLastOneDied()
    {
        var launcher = new FakePiProcessLauncher();
        var settings = NSubstitute.Substitute.For<IProjectPoolSettingsRepository>();
        NSubstitute.SubstituteExtensions.ReturnsForAnyArgs(
            settings.GetAsync(default, default), new ProjectPoolSettings(5, TimeSpan.FromMinutes(30)));
        await using var pool = new PiSessionPool(launcher, settings, NullLoggerFactory.Instance);
        var request = StubRequest();

        var first = await pool.GetOrCreateAsync(request.ProjectId, request.Role, request, CancellationToken.None);
        Assert.Same(first, await pool.GetOrCreateAsync(request.ProjectId, request.Role, request, CancellationToken.None));
        await Assert.ThrowsAsync<InvalidOperationException>(() => first.SendAsync("hi", null, CancellationToken.None));

        Assert.NotSame(first, await pool.GetOrCreateAsync(request.ProjectId, request.Role, request, CancellationToken.None));
        Assert.Equal(2, launcher.Launches.Count);
    }

    [Fact]
    public async Task SendAsync_UpdatesLastUsedAt()
    {
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None);
        var before = session.LastUsedAt;

        launcher.Handles[0].EnqueueStdoutLine("""{"type":"done"}""");
        await Task.Delay(20);
        await session.SendAsync("ping", null, CancellationToken.None);

        Assert.True(session.LastUsedAt > before, "LastUsedAt must advance after a send");
    }

    [Fact]
    public async Task DisposeAsync_StopsHandle_AndIsIdempotent()
    {
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None);

        await session.DisposeAsync();
        await session.DisposeAsync();

        Assert.True(launcher.Handles[0].HasExited);
    }

    [Fact]
    public async Task SendAsync_CompletesOn_AgentEnd_WhenNoDoneEmitted()
    {
        // pi 0.57.1 emits agent_end instead of done — drain must treat both as terminal.
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None);

        var handle = launcher.Handles.Single();
        handle.EnqueueStdoutLine("""{"type":"agent_end","messages":[]}""");

        var cts = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        await session.SendAsync("hi", null, cts.Token);  // must not hang
    }

    [Fact]
    public async Task SendAsync_StreamsTokens_FromMessageUpdateTextDelta()
    {
        // pi 0.57.1 wraps text deltas in message_update.assistantMessageEvent.delta,
        // not as a top-level text_delta event.
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None);

        var handle = launcher.Handles.Single();
        handle.EnqueueStdoutLine("""{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"hello ","contentIndex":0}}""");
        handle.EnqueueStdoutLine("""{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"world","contentIndex":0}}""");
        handle.EnqueueStdoutLine("""{"type":"agent_end","messages":[]}""");

        var tokens = new List<string>();
        await session.SendAsync("hi", t => { tokens.Add(t); return Task.CompletedTask; }, CancellationToken.None);

        Assert.Equal(["hello ", "world"], tokens);
    }

    private static PiLaunchRequest StubRequest() => new(
        ProjectId: Guid.NewGuid(),
        Role: "helper",
        SystemPrompt: "you are a stub",
        McpJson: "{}",
        OrchestratorUrl: "http://localhost:5000",
        Provider: null,
        Model: null);
}
