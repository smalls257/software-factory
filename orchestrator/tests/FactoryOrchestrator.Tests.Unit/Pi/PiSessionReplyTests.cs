using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Pi;

/// <summary>A turn can hold several assistant messages; only the last one is the answer.</summary>
public sealed class PiSessionReplyTests
{
    [Fact]
    public async Task SendAsync_ReturnsOnlyTheFinalMessage_WhenTheAgentCalledAToolFirst()
    {
        var (session, handle) = await StartAsync();
        handle.EnqueueStdoutLine("""{"type":"agent_start"}""");
        EnqueueAssistantText(handle, "Hi! Let me look that up.");
        handle.EnqueueStdoutLine("""{"type":"tool_execution_start","toolCallId":"t1","toolName":"get_project_summary"}""");
        handle.EnqueueStdoutLine("""{"type":"tool_execution_end","toolCallId":"t1","toolName":"get_project_summary","result":{}}""");
        EnqueueAssistantText(handle, "Hi! Your project is simple-todo-api.");
        handle.EnqueueStdoutLine("""{"type":"agent_end","messages":[]}""");

        var reply = await session.SendAsync("hello", onToken: null, CancellationToken.None);

        Assert.Equal("Hi! Your project is simple-todo-api.", reply);
    }

    [Fact]
    public async Task SendAsync_ReturnsTheStreamedText_ForASingleMessageTurn()
    {
        var (session, handle) = await StartAsync();
        handle.EnqueueStdoutLine("""{"type":"text_delta","text":"hello "}""");
        handle.EnqueueStdoutLine("""{"type":"text_delta","text":"world"}""");
        handle.EnqueueStdoutLine("""{"type":"done"}""");

        var reply = await session.SendAsync("hi", onToken: null, CancellationToken.None);

        Assert.Equal("hello world", reply);
    }

    private static void EnqueueAssistantText(FakePiProcessHandle handle, string text)
    {
        handle.EnqueueStdoutLine("""{"type":"message_start","message":{"role":"assistant","content":[]}}""");
        foreach (var word in text.Split(' ', StringSplitOptions.None).Select((w, i) => i == 0 ? w : " " + w))
            handle.EnqueueStdoutLine($$$"""{"type":"message_update","assistantMessageEvent":{"type":"text_delta","delta":"{{{word}}}"}}""");
        handle.EnqueueStdoutLine("""{"type":"message_end","message":{"role":"assistant","content":[]}}""");
    }

    private static async Task<(PiSession Session, FakePiProcessHandle Handle)> StartAsync()
    {
        var launcher = new FakePiProcessLauncher();
        var request = new PiLaunchRequest(
            ProjectId: Guid.NewGuid(), Role: "helper", SystemPrompt: "stub", McpJson: "{}",
            OrchestratorUrl: "http://localhost:5000", Provider: null, Model: null);
        var session = await PiSession.StartAsync(launcher, request, NullLogger<PiSession>.Instance, CancellationToken.None);
        return (session, launcher.Handles.Single());
    }
}
