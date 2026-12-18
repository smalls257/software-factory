using System.ComponentModel;
using FactoryOrchestrator.Mcp.Services;
using ModelContextProtocol.Server;

namespace FactoryOrchestrator.Mcp.Tools;

[McpServerToolType]
public sealed class RunTools
{
    [McpServerTool, Description(
        "List runs. Optionally filter by taskId to see all runs for a specific task.")]
    public static async Task<string> ListRuns(
        IOrchestratorApiClient api,
        [Description("Optional task UUID to filter runs by.")] string? taskId = null)
    {
        var doc = await api.ListRunsAsync(taskId);
        return doc.RootElement.GetRawText();
    }

    [McpServerTool, Description("Get details for a specific run by its ID, including status, PR URL, and error.")]
    public static async Task<string> GetRun(
        IOrchestratorApiClient api,
        [Description("The run UUID.")] string id)
    {
        var doc = await api.GetRunAsync(id);
        return doc is null ? $"Run '{id}' not found." : doc.RootElement.GetRawText();
    }
}
