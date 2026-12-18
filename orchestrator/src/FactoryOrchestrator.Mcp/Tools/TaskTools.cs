using System.ComponentModel;
using FactoryOrchestrator.Mcp.Services;
using ModelContextProtocol.Server;

namespace FactoryOrchestrator.Mcp.Tools;

[McpServerToolType]
public sealed class TaskTools
{
    [McpServerTool, Description(
        "List factory tasks. Optionally filter by status: Queued, Running, Completed, Failed, or Cancelled.")]
    public static async Task<string> ListTasks(
        IOrchestratorApiClient api,
        [Description("Optional status filter (Queued, Running, Completed, Failed, Cancelled).")] string? status = null)
    {
        var doc = await api.ListTasksAsync(status);
        return doc.RootElement.GetRawText();
    }

    [McpServerTool, Description("Get details for a specific task by its ID.")]
    public static async Task<string> GetTask(
        IOrchestratorApiClient api,
        [Description("The task UUID.")] string id)
    {
        var doc = await api.GetTaskAsync(id);
        return doc is null ? $"Task '{id}' not found." : doc.RootElement.GetRawText();
    }

    [McpServerTool, Description(
        "Create a new factory task. The task will be queued and picked up by the scheduler automatically.")]
    public static async Task<string> CreateTask(
        IOrchestratorApiClient api,
        [Description("GitHub repo in owner/name format, e.g. 'myorg/myrepo'.")] string repo,
        [Description("Description of the work to be done.")] string description,
        [Description("Exact Loop to run, as name@version, e.g. 'sf-acceptance@4'. A bare name or 'latest' is refused.")] string loopRef,
        [Description("Optional Loop parameter bindings as a JSON object, e.g. '{\"branch\":\"main\"}'.")] string? loopParams = null,
        [Description("Optional short title. Auto-generated from description if omitted.")] string? title = null,
        [Description("Optional walker phase name. Pass when creating tasks inside a phase so gate counts are scoped correctly.")] string? phaseName = null)
    {
        var doc = await api.CreateTaskAsync(new NewTask(repo, description, loopRef, loopParams, title, phaseName));
        return doc.RootElement.GetRawText();
    }

    [McpServerTool, Description("Cancel a queued or running task by ID.")]
    public static async Task<string> CancelTask(
        IOrchestratorApiClient api,
        [Description("The task UUID to cancel.")] string id)
    {
        var success = await api.CancelTaskAsync(id);
        return success ? $"Task '{id}' cancelled." : $"Failed to cancel task '{id}'.";
    }
}
