using System.Text.Json;
using FactoryOrchestrator.Mcp.Services;

namespace FactoryOrchestrator.Tests.Unit.Mcp;

internal sealed class InMemoryOrchestratorApiClient : IOrchestratorApiClient
{
    private readonly Dictionary<string, JsonElement> _tasks = new();
    private readonly Dictionary<string, JsonElement> _runs = new();

    public string? LastListStatusFilter { get; private set; }
    public string? LastRunTaskFilter { get; private set; }
    public List<NewTask> CreatedTasks { get; } = [];

    public string SeedTask(string title, string status)
    {
        var id = Guid.NewGuid().ToString();
        _tasks[id] = ToJson(new { id, title, status }).RootElement.Clone();
        return id;
    }

    public string SeedRun(string taskId, string status)
    {
        var id = Guid.NewGuid().ToString();
        _runs[id] = ToJson(new { id, taskId, status }).RootElement.Clone();
        return id;
    }

    public Task<JsonDocument> ListTasksAsync(string? status = null, CancellationToken ct = default)
    {
        LastListStatusFilter = status;
        var matching = _tasks.Values.Where(t => status is null || t.GetProperty("status").GetString() == status);
        return Task.FromResult(ToJson(matching));
    }

    public Task<JsonDocument?> GetTaskAsync(string id, CancellationToken ct = default) =>
        Task.FromResult(_tasks.TryGetValue(id, out var task) ? ToJson(task) : null);

    public Task<JsonDocument> CreateTaskAsync(NewTask task, CancellationToken ct = default)
    {
        CreatedTasks.Add(task);
        var id = Guid.NewGuid().ToString();
        var doc = ToJson(new { id, repo = task.Repo, description = task.Description, loopRef = task.LoopRef, status = "Queued" });
        _tasks[id] = doc.RootElement.Clone();
        return Task.FromResult(doc);
    }

    public Task<bool> CancelTaskAsync(string id, CancellationToken ct = default) =>
        Task.FromResult(_tasks.Remove(id));

    public Task<JsonDocument> ListRunsAsync(string? taskId = null, CancellationToken ct = default)
    {
        LastRunTaskFilter = taskId;
        var matching = _runs.Values.Where(r => taskId is null || r.GetProperty("taskId").GetString() == taskId);
        return Task.FromResult(ToJson(matching));
    }

    public Task<JsonDocument?> GetRunAsync(string id, CancellationToken ct = default) =>
        Task.FromResult(_runs.TryGetValue(id, out var run) ? ToJson(run) : null);

    private static JsonDocument ToJson(object value) => JsonDocument.Parse(JsonSerializer.Serialize(value));
}
