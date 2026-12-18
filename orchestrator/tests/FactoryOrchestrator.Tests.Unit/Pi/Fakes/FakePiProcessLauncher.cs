using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Unit.Pi.Fakes;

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
    private readonly System.Collections.Concurrent.BlockingCollection<string> _stdoutLines = new();
    private readonly TaskCompletionSource _exit = new();

    public TextWriter StandardInput => _stdin;
    public TextReader StandardOutput { get; }
    public bool HasExited { get; private set; }
    public string RecentErrorOutput { get; set; } = "";

    /// <summary>Real pipes block while pi is quiet; set this to model a live process instead of EOF.</summary>
    public bool BlockWhenStdoutEmpty { get; set; }

    public int UnreadStdoutLines => _stdoutLines.Count;

    public string StdinSoFar => _stdin.ToString();

    public FakePiProcessHandle()
    {
        StandardOutput = new QueueReader(_stdoutLines, () => BlockWhenStdoutEmpty);
    }

    public void EnqueueStdoutLine(string line) => _stdoutLines.Add(line);

    public Task WaitForExitAsync(CancellationToken ct) => _exit.Task;

    public ValueTask DisposeAsync()
    {
        HasExited = true;
        _stdoutLines.CompleteAdding();
        _exit.TrySetResult();
        return ValueTask.CompletedTask;
    }

    private sealed class QueueReader(
        System.Collections.Concurrent.BlockingCollection<string> lines, Func<bool> blockWhenEmpty) : TextReader
    {
        public override string? ReadLine() =>
            lines.TryTake(out var line, blockWhenEmpty() ? Timeout.Infinite : 0) ? line : null;
    }
}
