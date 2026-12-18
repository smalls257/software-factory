using System.Diagnostics;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Builds PTY-wrapped ProcessStartInfo for interactive agent sessions and
/// manages agent Docker containers. All process-construction and container
/// lifecycle logic lives here so the controller stays a thin WebSocket layer.
/// </summary>
public class TerminalSessionFactory : ITerminalSessionFactory
{
    private readonly PiConversationOptions _opts;
    private readonly IMcpConfigGenerator _mcpConfig;
    private readonly string _orchestratorUrl;
    private readonly AgentContainerDocker _containers;

    public string StackLabel { get; }

    public TerminalSessionFactory(
        IOptions<PiConversationOptions> options,
        IMcpConfigGenerator mcpConfig,
        IConfiguration configuration)
    {
        _opts = options.Value;
        _mcpConfig = mcpConfig;
        _orchestratorUrl = configuration["HelperOrchestratorUrl"] ?? configuration["OrchestratorUrl"] ?? "http://localhost:5085";
        StackLabel = BuildStackLabel(configuration["FACTORY_STACK_ROLE"]);
        _containers = new AgentContainerDocker(StackLabel);
    }

    // Empty counts as unset, and the default matches what context-service reports, so every
    // service in one stack agrees on the owner without each compose file spelling it out.
    private static string BuildStackLabel(string? role) =>
        $"factory.stack={(string.IsNullOrWhiteSpace(role) ? "live" : role.Trim())}";

    // ── Public API ───────────────────────────────────────────────────────────

    public (ProcessStartInfo Psi, string? StagingDir) BuildProcessStartInfo(
        string role, Guid conversationId, int cols, int rows,
        AgentRoleConfig? roleConfig, Project? project, string? containerName)
    {
        var psi = CreateBasePsi();
        DotEnvFileLoader.LoadInto(psi, _opts.WorkingDirectory ?? ".");
        _opts.RoleDockerImages.TryGetValue(role, out var dockerImage);
        var useDocker = !string.IsNullOrEmpty(dockerImage);
        var orchestratorUrl = ResolveOrchestratorUrl(useDocker);

        psi.ArgumentList.Add(Path.Combine(_opts.WorkingDirectory ?? ".", "pty_wrap.py"));
        psi.ArgumentList.Add(cols.ToString());
        psi.ArgumentList.Add(rows.ToString());

        var stagingDir = useDocker
            ? AppendDockerArgs(psi, role, orchestratorUrl, roleConfig, containerName, dockerImage!)
            : AppendLocalMcpConfig(psi, role, orchestratorUrl);

        AppendPiCommand(psi, role, conversationId, roleConfig, project, useDocker);
        AppendGreeting(psi, role, roleConfig);

        return (psi, stagingDir);
    }

    public int CountRunningAgentContainers() => _containers.CountRunning();

    public AgentContainerKillResult KillAgentContainer(string nameOrId) => _containers.Kill(nameOrId);

    public IEnumerable<AgentContainerInfo> ListAgentContainers() => _containers.List();

    internal string[] BuildListArgs(string format) => _containers.BuildListArgs(format);

    // ── Process construction ─────────────────────────────────────────────────

    private ProcessStartInfo CreateBasePsi() => new()
    {
        FileName = _opts.PythonExecutable,
        WorkingDirectory = _opts.WorkingDirectory,
        RedirectStandardInput = true,
        RedirectStandardOutput = true,
        RedirectStandardError = true,
        UseShellExecute = false,
    };

    private string ResolveOrchestratorUrl(bool useDocker)
    {
        // Off the host network, "localhost" inside the container is the container itself.
        return useDocker
            ? _orchestratorUrl.Replace("localhost", "host.docker.internal", StringComparison.OrdinalIgnoreCase)
            : _orchestratorUrl;
    }

    private string? AppendDockerArgs(
        ProcessStartInfo psi, string role, string orchestratorUrl,
        AgentRoleConfig? roleConfig, string? containerName, string dockerImage)
    {
        var stagingDir = AppendDockerVolumeArgs(psi, role, roleConfig, containerName);
        AppendDockerEnvArgs(psi, role, orchestratorUrl, roleConfig);
        psi.ArgumentList.Add(dockerImage);
        return stagingDir;
    }

    private string? AppendDockerVolumeArgs(
        ProcessStartInfo psi, string role, AgentRoleConfig? roleConfig, string? containerName)
    {
        psi.ArgumentList.Add("docker"); psi.ArgumentList.Add("run");
        psi.ArgumentList.Add("--rm"); psi.ArgumentList.Add("-it");
        psi.ArgumentList.Add("--workdir=/home/agent");
        AppendDockerIsolationArgs(psi);

        if (!string.IsNullOrEmpty(containerName))
        { psi.ArgumentList.Add("--name"); psi.ArgumentList.Add(containerName); }

        psi.ArgumentList.Add("--label"); psi.ArgumentList.Add(ITerminalSessionFactory.ContainerLabel);
        psi.ArgumentList.Add("--label"); psi.ArgumentList.Add(StackLabel);
        psi.ArgumentList.Add("--label"); psi.ArgumentList.Add($"factory.role={role}");

        return AppendGeneratedModelsJsonMount(psi, roleConfig);
    }

    // The container runs model-steered shell commands, so it gets no host network (it reaches the
    // orchestrator and model host through explicit host entries only), no capabilities, and no
    // mount of the host source tree: factory/.env and pty_wrap.py live there, and the
    // orchestrator executes pty_wrap.py as root, so a writable or readable mount led to host root
    // (F-09). The image already carries the tool servers at /opt/factory_pkg.
    private void AppendDockerIsolationArgs(ProcessStartInfo psi)
    {
        psi.ArgumentList.Add("--user=agent");
        psi.ArgumentList.Add("--cap-drop=ALL");
        psi.ArgumentList.Add("--security-opt=no-new-privileges");
        HelperContainerNetwork.AddArgs(psi.ArgumentList, _opts);
        foreach (var host in _opts.ExtraHosts)
            psi.ArgumentList.Add($"--add-host={host}");
    }

    // Mounts a per-session, DB-generated models.json (custom provider registry) -- never the
    // whole ~/.pi/agent/ directory, which would overwrite the container's baked settings.json
    // and wipe the pi-mcp-adapter package registration done at image build (tracker #25's
    // constraint, still true of the file we generate now). Previously this mounted a
    // hand-maintained host file that the DB-driven --provider/--model selection could silently
    // drift from ("Unknown provider" breaks); the DB (via context-service) is now the sole
    // source, mirroring how the Python pipeline writes models.json fresh per run.
    private string? AppendGeneratedModelsJsonMount(ProcessStartInfo psi, AgentRoleConfig? roleConfig)
    {
        var staged = ModelsJsonStagingWriter.Write(roleConfig);
        if (staged is not { } stagedFile) return null;

        psi.ArgumentList.Add("-v");
        psi.ArgumentList.Add($"{stagedFile.HostPath}:/home/agent/.pi/agent/models.json");
        return stagedFile.StagingDir;
    }

    private void AppendDockerEnvArgs(
        ProcessStartInfo psi, string role, string orchestratorUrl, AgentRoleConfig? roleConfig)
    {
        psi.ArgumentList.Add("-e"); psi.ArgumentList.Add($"ORCHESTRATOR_URL={orchestratorUrl}");
        psi.ArgumentList.Add("-e"); psi.ArgumentList.Add("PYTHONPATH=/opt/factory_pkg");

        // Provider env passes through HelperProviderEnv so a worker-held secret ref is refused
        // here instead of reaching the container as a literal API key.
        if (roleConfig?.Provider is { } provider)
            foreach (var (key, val) in HelperProviderEnv.ForHelperOrThrow(provider.EnvVars, provider.Id))
                if (!string.IsNullOrEmpty(key) && !string.IsNullOrEmpty(val))
                { psi.ArgumentList.Add("-e"); psi.ArgumentList.Add($"{key}={val}"); }

        // Identity only. The App private key stays on the orchestrator and workers: the helper
        // container's tools read from the orchestrator and never need to mint GitHub tokens (F-09).
        foreach (var envKey in new[] { "GITHUB_OWNER", "GITHUB_APP_ID", "GITHUB_APP_INSTALLATION_ID" })
        {
            var val = Environment.GetEnvironmentVariable(envKey);
            if (!string.IsNullOrEmpty(val))
            { psi.ArgumentList.Add("-e"); psi.ArgumentList.Add($"{envKey}={val}"); }
        }

        // MCP server config -- entrypoint.sh writes this to ~/.pi/mcp.json
        var mcpJson = _mcpConfig.BuildForTerminal(role, orchestratorUrl, useDocker: true);
        psi.ArgumentList.Add("-e"); psi.ArgumentList.Add($"PI_MCP_JSON={mcpJson}");
    }

    private string? AppendLocalMcpConfig(ProcessStartInfo psi, string role, string orchestratorUrl)
    {
        psi.EnvironmentVariables["ORCHESTRATOR_URL"] = _orchestratorUrl;
        string? stagingDir = null;

        if (_opts.RoleModules.ContainsKey(role))
        {
            var mcpJson = _mcpConfig.BuildForTerminal(role, _orchestratorUrl, useDocker: false);
            stagingDir = StageLocalMcpJson(mcpJson);
            psi.EnvironmentVariables["HOME"] = stagingDir;
        }

        var venvBin = Path.GetDirectoryName(_opts.PythonExecutable);
        if (!string.IsNullOrEmpty(venvBin))
        {
            var currentPath = Environment.GetEnvironmentVariable("PATH") ?? "";
            psi.EnvironmentVariables["PATH"] = $"{venvBin}:{currentPath}";
        }

        return stagingDir;
    }

    // mcp.json embeds a read-only session token (McpConfigGenerator.BuildEnv) -- the same credential-exposure shape
    // ModelsJsonStagingWriter documents for models.json's apiKey, and the same shape
    // ProcessPiLauncher.CreateLocalPsiStagingDir already fixed for its own pi-conv-* staging
    // dir. This is the local/non-Docker PTY counterpart; owner-only permissions apply here
    // for the same reason, mirrored rather than reinvented.
    private static string StageLocalMcpJson(string mcpJson)
    {
        var stagingDir = Path.Combine(Path.GetTempPath(), $"pi-term-{Guid.NewGuid():N}");
        CreateOwnerOnlyDirectory(stagingDir);
        var piDir = Path.Combine(stagingDir, ".pi");
        CreateOwnerOnlyDirectory(piDir);
        var mcpJsonPath = Path.Combine(piDir, "mcp.json");
        File.WriteAllText(mcpJsonPath, mcpJson);
        RestrictFileToOwner(mcpJsonPath);
        return stagingDir;
    }

    private static void CreateOwnerOnlyDirectory(string path)
    {
        if (OperatingSystem.IsWindows())
        { Directory.CreateDirectory(path); return; }
        Directory.CreateDirectory(path,
            UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
    }

    private static void RestrictFileToOwner(string path)
    {
        if (OperatingSystem.IsWindows()) return;
        File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite);
    }

    private void AppendPiCommand(
        ProcessStartInfo psi, string role, Guid conversationId,
        AgentRoleConfig? roleConfig, Project? project, bool useDocker)
    {
        psi.ArgumentList.Add(useDocker ? "pi" : _opts.PiExecutable);

        // --system-prompt replaces PI's built-in default prompt.
        // Append session IDs so the agent can call log_response / create_task correctly.
        if (!string.IsNullOrWhiteSpace(roleConfig?.SystemPrompt))
        {
            var systemPrompt = $"{roleConfig.SystemPrompt}\n\nconversation_id: {conversationId}";
            if (project is not null)
                systemPrompt += $"\nproject_id: {project.Id}";
            psi.ArgumentList.Add("--system-prompt");
            psi.ArgumentList.Add(systemPrompt);
        }

        // PI provider/model: prefer explicit PI_PROVIDER/PI_MODEL (supports custom
        // providers registered in models.json), fall back to AgentProvider mapping.
        var piProvider = AgentProviderResolver.ResolvePiProvider(roleConfig);
        if (piProvider is not null)
        { psi.ArgumentList.Add("--provider"); psi.ArgumentList.Add(piProvider); }

        var piModel = AgentProviderResolver.ResolvePiModel(roleConfig);
        if (piModel is not null)
        { psi.ArgumentList.Add("--model"); psi.ArgumentList.Add(piModel); }
    }

    private static void AppendGreeting(ProcessStartInfo psi, string role, AgentRoleConfig? roleConfig)
    {
        var displayName = roleConfig?.DisplayName ?? role;
        psi.EnvironmentVariables["PI_GREETING"] = $"[ {displayName} ] Type your message below.";
        psi.EnvironmentVariables["PI_INITIAL_PROMPT"] = InitialPrompt;
    }

    private const string InitialPrompt = "Please introduce yourself briefly and ask how you can help.";
}
