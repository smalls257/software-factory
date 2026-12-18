using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Mcp.Services;

public class OrchestratorApiOptions
{
    public string BaseUrl { get; set; } = "http://localhost:5000";
}

/// <param name="LoopRef">Exact "name@version" of the Loop to run.</param>
/// <param name="LoopParamsJson">The Loop's parameter bindings as JSON object text; null when it takes none.</param>
public sealed record NewTask(
    string Repo,
    string Description,
    string LoopRef,
    string? LoopParamsJson = null,
    string? Title = null,
    string? PhaseName = null);

public interface IOrchestratorApiClient
{
    Task<JsonDocument> ListTasksAsync(string? status = null, CancellationToken ct = default);
    Task<JsonDocument?> GetTaskAsync(string id, CancellationToken ct = default);
    Task<JsonDocument> CreateTaskAsync(NewTask task, CancellationToken ct = default);
    Task<bool> CancelTaskAsync(string id, CancellationToken ct = default);
    Task<JsonDocument> ListRunsAsync(string? taskId = null, CancellationToken ct = default);
    Task<JsonDocument?> GetRunAsync(string id, CancellationToken ct = default);
}

public class OrchestratorApiClient(HttpClient http) : IOrchestratorApiClient
{
    public async Task<JsonDocument> ListTasksAsync(string? status = null, CancellationToken ct = default)
    {
        var url = "/api/tasks" + (status is not null ? $"?status={status}" : "");
        var resp = await http.GetAsync(url, ct);
        resp.EnsureSuccessStatusCode();
        return JsonDocument.Parse(await resp.Content.ReadAsStringAsync(ct));
    }

    public async Task<JsonDocument?> GetTaskAsync(string id, CancellationToken ct = default)
    {
        var resp = await http.GetAsync($"/api/tasks/{id}", ct);
        if (resp.StatusCode == System.Net.HttpStatusCode.NotFound) return null;
        resp.EnsureSuccessStatusCode();
        return JsonDocument.Parse(await resp.Content.ReadAsStringAsync(ct));
    }

    public async Task<JsonDocument> CreateTaskAsync(NewTask task, CancellationToken ct = default)
    {
        var resp = await http.PostAsync("/api/tasks",
            new StringContent(CreateTaskBody(task), Encoding.UTF8, "application/json"), ct);
        resp.EnsureSuccessStatusCode();
        return JsonDocument.Parse(await resp.Content.ReadAsStringAsync(ct));
    }

    // camelCase because the Api binds camelCase: a snake_case key is silently dropped by the
    // model binder, which would create the task with no phase and no Loop params.
    // loopParams goes out as a JSON object, never as a quoted string, which the Api refuses.
    public static string CreateTaskBody(NewTask task)
    {
        using var loopParams = task.LoopParamsJson is null ? null : JsonDocument.Parse(task.LoopParamsJson);
        return JsonSerializer.Serialize(new
        {
            repo = task.Repo,
            description = task.Description,
            loopRef = task.LoopRef,
            loopParams = loopParams?.RootElement,
            title = task.Title,
            phaseName = task.PhaseName,
        }, new JsonSerializerOptions { DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull });
    }

    public async Task<bool> CancelTaskAsync(string id, CancellationToken ct = default)
    {
        var resp = await http.DeleteAsync($"/api/tasks/{id}", ct);
        return resp.IsSuccessStatusCode;
    }

    public async Task<JsonDocument> ListRunsAsync(string? taskId = null, CancellationToken ct = default)
    {
        var url = "/api/runs" + (taskId is not null ? $"?taskId={taskId}" : "");
        var resp = await http.GetAsync(url, ct);
        resp.EnsureSuccessStatusCode();
        return JsonDocument.Parse(await resp.Content.ReadAsStringAsync(ct));
    }

    public async Task<JsonDocument?> GetRunAsync(string id, CancellationToken ct = default)
    {
        var resp = await http.GetAsync($"/api/runs/{id}", ct);
        if (resp.StatusCode == System.Net.HttpStatusCode.NotFound) return null;
        resp.EnsureSuccessStatusCode();
        return JsonDocument.Parse(await resp.Content.ReadAsStringAsync(ct));
    }
}
