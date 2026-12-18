using System.Diagnostics;
using System.Net.WebSockets;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// Thin WebSocket transport for interactive PI sessions.
/// Process construction and container management are delegated to
/// <see cref="ITerminalSessionFactory"/> in Infrastructure.
/// </summary>
[ApiController]
public class TerminalController(
    IConversationRepository conversations,
    IProjectRepository projects,
    IAgentConfigClient agentConfigClient,
    ITerminalSessionFactory sessionFactory,
    IActiveAgentContainerRegistry liveSessions,
    IOptions<PiConversationOptions> options,
    ILogger<TerminalController> logger,
    IFactorySettingsRepository? settings = null,
    ILocalRuntimeBridge? localRuntimeBridge = null) : ControllerBase
{
    private readonly PiConversationOptions _opts = options.Value;

    [HttpGet("api/projects/{id:guid}/terminal")]
    public async Task TerminalAsync(
        Guid id,
        [FromQuery] string role = "helper",
        [FromQuery] int cols = 220,
        [FromQuery] int rows = 50,
        [FromQuery] string? runtime = null,
        CancellationToken ct = default)
    {
        if (!HttpContext.WebSockets.IsWebSocketRequest)
        {
            HttpContext.Response.StatusCode = StatusCodes.Status400BadRequest;
            return;
        }

        var projectMaybe = await projects.GetByIdAsync(id, ct);
        if (projectMaybe.HasNoValue)
        {
            HttpContext.Response.StatusCode = StatusCodes.Status404NotFound;
            return;
        }

        if (localRuntimeBridge is not null && await ShouldRelayToLocalRuntimeAsync(runtime, ct))
        {
            logger.LogInformation("Relaying terminal to local runtime: project={ProjectId} role={Role}", id, role);
            using var localWs = await HttpContext.WebSockets.AcceptWebSocketAsync();
            await localRuntimeBridge.RelayPtyAsync(localWs, cols, rows, ct);
            return;
        }

        await RunContainerTerminalAsync(id, projectMaybe.Value, role, cols, rows, ct);
    }

    private async Task<bool> ShouldRelayToLocalRuntimeAsync(string? runtime, CancellationToken ct)
    {
        if (IsLocalRuntimeAlias(runtime)) return true;
        if (!string.IsNullOrWhiteSpace(runtime) || settings is null) return false;
        var useLocal = await settings.GetAsync(SettingsController.UseLocalForChatKey, ct);
        return string.Equals(useLocal, "true", StringComparison.OrdinalIgnoreCase);
    }

    private static bool IsLocalRuntimeAlias(string? runtime) =>
        runtime?.Trim().ToLowerInvariant() is "local_claude" or "local_cli" or "local-cli" or "claude-code" or "claude_code";

    private async Task RunContainerTerminalAsync(
        Guid id, Project project, string role, int cols, int rows, CancellationToken ct)
    {
        _opts.RoleDockerImages.TryGetValue(role, out var imageForCap);
        if (await RejectIfContainerCapReachedAsync(imageForCap, ct)) return;

        // Fetch before AcceptWebSocketAsync so context-service 5xx surfaces as HTTP error.
        var roleConfig = await agentConfigClient.GetRoleConfigAsync(role, ct);
        using var ws = await HttpContext.WebSockets.AcceptWebSocketAsync();

        var conversation = await GetOrCreateConversationAsync(id, role, ct);
        var containerName = string.IsNullOrEmpty(imageForCap)
            ? null
            : $"factory-{role}-{conversation.Id.ToString("N")[..12]}";

        if (containerName is not null)
            sessionFactory.KillAgentContainer(containerName);

        var (psi, stagingDir) = sessionFactory.BuildProcessStartInfo(
            role, conversation.Id, cols, rows, roleConfig, project, containerName);

        using var process = Process.Start(psi)
            ?? throw new InvalidOperationException($"Failed to start PTY wrapper for role '{role}'");

        if (containerName is not null)
            liveSessions.Claim(containerName);

        try
        {
            logger.LogInformation(
                "Terminal started: project={ProjectId} role={Role} conv={ConvId} pid={Pid} container={Container}",
                id, role, conversation.Id, process.Id, containerName ?? "none");
            await PipeUntilExitAsync(process, ws, containerName, stagingDir, id, role, conversation.Id, ct);
        }
        finally
        {
            if (containerName is not null)
                liveSessions.Release(containerName);
        }

        logger.LogInformation("Terminal ended: project={ProjectId} role={Role}", id, role);
    }

    private async Task<bool> RejectIfContainerCapReachedAsync(string? imageForCap, CancellationToken ct)
    {
        var maxCap = await ResolveMaxConcurrentContainersAsync(ct);
        if (string.IsNullOrEmpty(imageForCap) || maxCap <= 0) return false;

        var running = sessionFactory.CountRunningAgentContainers();
        if (running < maxCap) return false;

        HttpContext.Response.StatusCode = StatusCodes.Status429TooManyRequests;
        await HttpContext.Response.WriteAsJsonAsync(new
        {
            error = $"Agent container cap reached ({running}/{maxCap}). " +
                    "Kill existing sessions or raise MaxConcurrentAgentContainers in settings."
        }, ct);
        return true;
    }

    private async Task<Conversation> GetOrCreateConversationAsync(Guid projectId, string role, CancellationToken ct)
    {
        var convMaybe = await conversations.GetLatestForProjectAsync(projectId, role, ct);
        return convMaybe.HasValue
            ? convMaybe.Value
            : await conversations.CreateAsync(new Conversation { ProjectId = projectId, AgentRole = role }, ct);
    }

    private async Task<int> ResolveMaxConcurrentContainersAsync(CancellationToken ct)
    {
        if (settings is null) return _opts.MaxConcurrentAgentContainers;
        var raw = await settings.GetAsync(AgentContainersController.MaxConcurrentKey, ct);
        if (!int.TryParse(raw, out var persisted) || persisted < 0)
            return _opts.MaxConcurrentAgentContainers;
        _opts.MaxConcurrentAgentContainers = persisted;
        return persisted;
    }

    // Reclaims the credential-bearing staging dir on every exit, including WebSocket drops.
    private async Task PipeUntilExitAsync(
        Process process, WebSocket ws, string? containerName, string? stagingDir,
        Guid projectId, string role, Guid conversationId, CancellationToken ct)
    {
        using var linkedCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        try
        {
            await TerminalStdioPump.PumpUntilExitAsync(
                process, ws, containerName, projectId, role, conversationId, linkedCts, logger);
        }
        finally
        {
            if (stagingDir is not null)
                try { Directory.Delete(stagingDir, recursive: true); } catch { }
        }

        if (containerName is not null)
            sessionFactory.KillAgentContainer(containerName);

        if (ws.State == WebSocketState.Open)
            await ws.CloseAsync(WebSocketCloseStatus.NormalClosure, "process exited", CancellationToken.None);
    }
}
