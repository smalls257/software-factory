using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Pi;

/// <summary>Replays the event shapes pi 0.57 writes when the provider fails, retries and recovers.</summary>
public sealed class PiSessionRetryTests
{
    private const string LoadError = "500 model name=Qwen failed to load";
    private static readonly TimeSpan ShortGrace = TimeSpan.FromMilliseconds(200);

    [Fact]
    public async Task SendAsync_FailsWithTheProviderError_WhenEveryRetryFails()
    {
        var (session, handle) = await StartAsync();
        EnqueueFailedAttempt(handle);
        EnqueueRetryStart(handle, attempt: 1);
        EnqueueFailedAttempt(handle);
        EnqueueRetryStart(handle, attempt: 2);
        EnqueueFailedAttempt(handle);
        handle.EnqueueStdoutLine($$"""{"type":"auto_retry_end","success":false,"attempt":2,"finalError":"{{LoadError}}"}""");

        var error = await Assert.ThrowsAsync<PiTurnFailedException>(() => session.SendAsync("hi", null, CancellationToken.None));

        Assert.Equal(LoadError, error.ProviderError);
        Assert.Equal(0, handle.UnreadStdoutLines);
        Assert.True(session.IsUsable);
    }

    [Fact]
    public async Task SendAsync_ReturnsTheRetryAnswer_AndLeavesNothingForTheNextTurn()
    {
        var (session, handle) = await StartAsync();
        EnqueueFailedAttempt(handle);
        EnqueueRetryStart(handle, attempt: 1);
        handle.EnqueueStdoutLine("""{"type":"agent_start"}""");
        handle.EnqueueStdoutLine("""{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"recovered"}}""");
        handle.EnqueueStdoutLine("""{"type":"auto_retry_end","success":true,"attempt":1}""");
        handle.EnqueueStdoutLine("""{"type":"turn_end"}""");
        handle.EnqueueStdoutLine("""{"type":"agent_end","messages":[{"role":"assistant","content":[],"stopReason":"stop"}]}""");
        handle.EnqueueStdoutLine("""{"type":"text_delta","text":"next turn"}""");
        handle.EnqueueStdoutLine("""{"type":"done"}""");

        var first = new List<string>();
        await session.SendAsync("hi", t => { first.Add(t); return Task.CompletedTask; }, CancellationToken.None);
        var second = new List<string>();
        await session.SendAsync("again", t => { second.Add(t); return Task.CompletedTask; }, CancellationToken.None);

        Assert.Equal(["recovered"], first);
        Assert.Equal(["next turn"], second);
    }

    [Fact]
    public async Task SendAsync_FailsWithTheErrorMessage_WhenPiDoesNotRetry()
    {
        var (session, handle) = await StartAsync();
        handle.BlockWhenStdoutEmpty = true;
        EnqueueFailedAttempt(handle, "400 invalid request: prompt too long");

        var error = await Assert.ThrowsAsync<PiTurnFailedException>(
            () => session.SendAsync("hi", null, CancellationToken.None).WaitAsync(TimeSpan.FromSeconds(10)));

        Assert.Equal("400 invalid request: prompt too long", error.ProviderError);
        await session.DisposeAsync();
    }

    [Fact]
    public async Task SendAsync_KeepsALateRetryLine_WhenTheGraceExpiredFirst()
    {
        var (session, handle) = await StartAsync();
        handle.BlockWhenStdoutEmpty = true;
        EnqueueFailedAttempt(handle);
        await Assert.ThrowsAsync<PiTurnFailedException>(() => session.SendAsync("hi", null, CancellationToken.None));

        handle.EnqueueStdoutLine("""{"type":"text_delta","text":"late"}""");
        handle.EnqueueStdoutLine("""{"type":"done"}""");
        var tokens = new List<string>();
        await session.SendAsync("again", t => { tokens.Add(t); return Task.CompletedTask; }, CancellationToken.None);

        Assert.Equal(["late"], tokens);
        await session.DisposeAsync();
    }

    [Fact]
    public async Task SendAsync_BehavesAsBefore_WhenTheTurnSucceeds()
    {
        var (session, handle) = await StartAsync();
        handle.EnqueueStdoutLine("""{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"hello"}}""");
        handle.EnqueueStdoutLine("""{"type":"agent_end","messages":[{"role":"assistant","content":[{"type":"text","text":"hello"}],"stopReason":"stop"}]}""");

        var tokens = new List<string>();
        await session.SendAsync("hi", t => { tokens.Add(t); return Task.CompletedTask; }, CancellationToken.None);

        Assert.Equal(["hello"], tokens);
    }

    private static async Task<(PiSession Session, FakePiProcessHandle Handle)> StartAsync()
    {
        var launcher = new FakePiProcessLauncher();
        var session = await PiSession.StartAsync(launcher, StubRequest(),
            NullLogger<PiSession>.Instance, CancellationToken.None, ShortGrace);
        return (session, launcher.Handles.Single());
    }

    private static void EnqueueFailedAttempt(FakePiProcessHandle handle, string error = LoadError)
    {
        var message = $$"""{"role":"assistant","content":[],"stopReason":"error","errorMessage":"{{error}}"}""";
        handle.EnqueueStdoutLine("""{"type":"agent_start"}""");
        handle.EnqueueStdoutLine($$"""{"type":"message_end","message":{{message}}}""");
        handle.EnqueueStdoutLine($$"""{"type":"turn_end","message":{{message}},"toolResults":[]}""");
        handle.EnqueueStdoutLine($$"""{"type":"agent_end","messages":[{{message}}]}""");
    }

    private static void EnqueueRetryStart(FakePiProcessHandle handle, int attempt) =>
        handle.EnqueueStdoutLine($$"""{"type":"auto_retry_start","attempt":{{attempt}},"maxAttempts":3,"delayMs":2000,"errorMessage":"{{LoadError}}"}""");

    private static PiLaunchRequest StubRequest() => new(
        ProjectId: Guid.NewGuid(), Role: "helper", SystemPrompt: "stub", McpJson: "{}",
        OrchestratorUrl: "http://localhost:5000", Provider: null, Model: null);
}
