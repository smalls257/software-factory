using System.Diagnostics;
using System.Net.WebSockets;
using System.Reflection;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Api;

// Security-review finding: the models.json credential staging dir must be reclaimed on every
// exit from the terminal's pipe loop, not just the happy path -- a WebSocketException from a
// closed browser tab is ordinary, not exceptional, and must not orphan a secret on disk.
//
// PipeUntilExitAsync is private and normally only reachable via a real WebSocket handshake and
// a real spawned process, neither of which is practical to drive from a unit test. This test
// instead calls the private method directly via reflection with an *unstarted* Process --
// accessing Process.HasExited on an unstarted process throws InvalidOperationException, which
// deterministically reproduces "something in the pipe loop throws" without relying on a timing-
// sensitive race (killing an already-exited process, a flaky WebSocketException, etc.). The
// stdout/stdin pipe helpers themselves already swallow their own exceptions and log a warning
// (see TerminalController.PipeStdoutToWsAsync/PipeWsToStdinAsync), so the only exception that
// can escape the try block un-swallowed is the process.HasExited check -- exactly what this
// test exercises.
public class TerminalControllerStagingDirCleanupTests
{
    [Fact]
    public async Task PipeUntilExitAsync_PipeLoopThrows_StillDeletesStagingDir()
    {
        var controller = new TerminalController(
            Substitute.For<IConversationRepository>(),
            Substitute.For<IProjectRepository>(),
            Substitute.For<IAgentConfigClient>(),
            Substitute.For<ITerminalSessionFactory>(),
            Substitute.For<IActiveAgentContainerRegistry>(),
            Options.Create(new PiConversationOptions()),
            NullLogger<TerminalController>.Instance);

        var stagingDir = Directory.CreateTempSubdirectory("terminal-cleanup-test-").FullName;
        File.WriteAllText(Path.Combine(stagingDir, "models.json"), """{"providers":{}}""");

        using var unstartedProcess = new Process(); // never started -> HasExited throws
        using var fakeSocket = new ImmediateCloseWebSocket();

        var pipeUntilExitAsync = typeof(TerminalController).GetMethod(
            "PipeUntilExitAsync", BindingFlags.NonPublic | BindingFlags.Instance);
        Assert.NotNull(pipeUntilExitAsync);

        // MethodInfo.Invoke on an async method returns the Task synchronously (reflection
        // invokes the method body directly, not through a Task-returning proxy), so no
        // TargetInvocationException wrapping occurs for exceptions the async state machine
        // captures into its returned Task -- they surface on awaiting that task, same as a
        // normal call site.
        var task = (Task)pipeUntilExitAsync!.Invoke(controller, [
            unstartedProcess, fakeSocket, null /* containerName */, stagingDir,
            Guid.NewGuid(), "architect", Guid.NewGuid(), CancellationToken.None,
        ])!;

        var thrown = await Record.ExceptionAsync(() => task);
        Assert.IsType<InvalidOperationException>(thrown);
        Assert.False(Directory.Exists(stagingDir), "staging dir must be deleted even though the pipe loop threw");
    }

    private sealed class ImmediateCloseWebSocket : WebSocket
    {
        public override WebSocketCloseStatus? CloseStatus => WebSocketCloseStatus.NormalClosure;
        public override string? CloseStatusDescription => null;
        public override WebSocketState State => WebSocketState.Open;
        public override string? SubProtocol => null;

        public override void Abort() { }
        public override void Dispose() { }

        public override Task CloseAsync(WebSocketCloseStatus closeStatus, string? statusDescription, CancellationToken cancellationToken)
            => Task.CompletedTask;

        public override Task CloseOutputAsync(WebSocketCloseStatus closeStatus, string? statusDescription, CancellationToken cancellationToken)
            => Task.CompletedTask;

        // Immediately reports a client-initiated close so PipeWsToStdinAsync exits its loop
        // without ever touching process.StandardInput.
        public override Task<WebSocketReceiveResult> ReceiveAsync(ArraySegment<byte> buffer, CancellationToken cancellationToken)
            => Task.FromResult(new WebSocketReceiveResult(0, WebSocketMessageType.Close, true));

        public override Task SendAsync(ArraySegment<byte> buffer, WebSocketMessageType messageType, bool endOfMessage, CancellationToken cancellationToken)
            => Task.CompletedTask;
    }
}
