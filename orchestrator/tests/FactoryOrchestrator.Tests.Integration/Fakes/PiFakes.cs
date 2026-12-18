using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Test double for IPiProcessLauncher. Records every launch and returns a handle
/// whose stdout is driven by a queue the test owns. Enables session-reuse assertions
/// (one launch across many sends) without subprocesses.
/// </summary>
public sealed class FakePiProcessLauncher : IPiProcessLauncher
{
    public List<PiLaunchRequest> Launches { get; } = [];
    public List<FakePiProcessHandle> Handles { get; } = [];

    public Task<IPiProcessHandle> LaunchAsync(PiLaunchRequest request, CancellationToken ct)
    {
        Launches.Add(request);
        var handle = new FakePiProcessHandle();
        Handles.Add(handle);
        return Task.FromResult<IPiProcessHandle>(handle);
    }
}

public sealed class FakePiProcessHandle : IPiProcessHandle
{
    private readonly StringWriter _stdin = new();
    private readonly Queue<string> _stdoutLines = new();
    private readonly TaskCompletionSource _exit = new();

    public TextWriter StandardInput => _stdin;
    public TextReader StandardOutput { get; }
    public bool HasExited { get; private set; }

    public string StdinSoFar => _stdin.ToString();

    public FakePiProcessHandle()
    {
        StandardOutput = new QueueReader(_stdoutLines);
    }

    public void EnqueueStdoutLine(string line) => _stdoutLines.Enqueue(line);

    public Task WaitForExitAsync(CancellationToken ct) => _exit.Task;

    public ValueTask DisposeAsync()
    {
        HasExited = true;
        _exit.TrySetResult();
        return ValueTask.CompletedTask;
    }

    // A live agent ends each turn with a done event. Only a dead one closes its output.
    private sealed class QueueReader(Queue<string> lines) : TextReader
    {
        public override string? ReadLine() =>
            lines.Count > 0 ? lines.Dequeue() : """{"type":"done"}""";
    }
}
