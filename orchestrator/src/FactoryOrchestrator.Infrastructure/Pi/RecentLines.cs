namespace FactoryOrchestrator.Infrastructure.Pi;

/// Keeps the last few lines of a stream that has to be read even when nobody wants it:
/// an unread stderr pipe fills up and blocks the process writing to it.
internal sealed class RecentLines(int capacity)
{
    private readonly Queue<string> _lines = new();

    public void Add(string? line)
    {
        if (string.IsNullOrWhiteSpace(line)) return;
        lock (_lines)
        {
            _lines.Enqueue(line);
            if (_lines.Count > capacity) _lines.Dequeue();
        }
    }

    public override string ToString()
    {
        lock (_lines) return string.Join('\n', _lines);
    }
}
