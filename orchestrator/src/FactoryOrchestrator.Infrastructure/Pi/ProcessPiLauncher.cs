using System.Diagnostics;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// Real IPiProcessLauncher. Spawns `pi --mode rpc --no-session` with system prompt
/// and MCP config. The launched process stays alive across turns — disposal terminates it.
///
/// Docker-mode launches claim their container name in <see cref="IActiveAgentContainerRegistry"/>
/// before the container can exist and release it in <see cref="ProcessHandle.DisposeAsync"/>'s
/// finally -- the same claim/release discipline TerminalController uses for PTY sessions --
/// so AgentContainerStalenessSweeper never reclaims a container this launcher still owns.
/// </summary>
public sealed class ProcessPiLauncher(
    IOptions<PiConversationOptions> options,
    IActiveAgentContainerRegistry liveContainers,
    ITerminalSessionFactory sessionFactory,
    ILogger<ProcessPiLauncher> logger) : IPiProcessLauncher
{
    private readonly PiConversationOptions _opts = options.Value;

    public Task<IPiProcessHandle> LaunchAsync(PiLaunchRequest request, CancellationToken ct)
    {
        var (psi, stagingDir, containerName) = BuildProcessStartInfo(request);
        if (containerName is not null)
        {
            // `docker run --rm -i` (no -t) does not reliably stop the container when the
            // docker CLI client dies -- ProcessHandle.StopProcessAsync only kills that CLI
            // process. A leaked container then holds this launch's deterministic --name
            // until AgentContainerStalenessSweeper's 30-minute grace period reclaims it,
            // failing every launch in between with "name already in use". Mirrors
            // TerminalController's pre-launch KillAgentContainer for the same name shape.
            sessionFactory.KillAgentContainer(containerName);
            liveContainers.Claim(containerName);
        }

        var proc = StartOrReleaseClaim(psi, stagingDir, request.Role, containerName);
        logger.LogInformation("Launched PI process for project={ProjectId} role={Role}", request.ProjectId, request.Role);
        var errors = new RecentLines(capacity: 20);
        proc.ErrorDataReceived += (_, line) => errors.Add(line.Data);
        proc.BeginErrorReadLine();
        return Task.FromResult<IPiProcessHandle>(new ProcessHandle(proc, stagingDir, containerName, liveContainers, errors));
    }

    // The models.json staging dir is written before the process exists (BuildProcessStartInfo
    // above), but ProcessHandle -- the only thing that owns cleanup after this point -- is
    // never constructed if Process.Start throws or returns null. Without this, a failed launch
    // (missing binary, docker daemon down, etc.) orphans the credential-bearing staging dir
    // AND leaves a phantom liveness claim forever, since no caller retains the path or name
    // to clean either up.
    private System.Diagnostics.Process StartOrReleaseClaim(
        ProcessStartInfo psi, string? stagingDir, string role, string? containerName)
    {
        try
        {
            return System.Diagnostics.Process.Start(psi)
                ?? throw new InvalidOperationException($"Failed to start PI for role '{role}'");
        }
        catch
        {
            if (containerName is not null) liveContainers.Release(containerName);
            if (stagingDir is not null)
                try { System.IO.Directory.Delete(stagingDir, recursive: true); } catch { /* best-effort cleanup */ }
            throw;
        }
    }

    /// <summary>Exposed for characterization tests — avoids spawning a real process.</summary>
    internal ProcessStartInfo BuildProcessStartInfoForTest(PiLaunchRequest request)
        => BuildProcessStartInfo(request).Psi;

    /// <summary>Exposed for tests that must clean up the generated-registry staging dir themselves.</summary>
    internal (ProcessStartInfo Psi, string? StagingDir) BuildProcessStartInfoWithStagingDirForTest(PiLaunchRequest request)
    {
        var (psi, stagingDir, _) = BuildProcessStartInfo(request);
        return (psi, stagingDir);
    }

    /// <summary>Exposed for tests asserting on the deterministic container name/claim behavior.</summary>
    internal static string BuildContainerNameForTest(Guid projectId, string role) => BuildContainerName(projectId, role);

    private (ProcessStartInfo Psi, string? StagingDir, string? ContainerName) BuildProcessStartInfo(PiLaunchRequest request)
    {
        var useDocker = _opts.RoleDockerImages.TryGetValue(request.Role, out var dockerImage);
        if (!useDocker)
        {
            var (localPsi, localStagingDir) = BuildLocalPsi(request);
            return (localPsi, localStagingDir, null);
        }
        return BuildDockerPsi(dockerImage!, request);
    }

    private (ProcessStartInfo Psi, string? StagingDir, string? ContainerName) BuildDockerPsi(string image, PiLaunchRequest request)
    {
        var dockerUrl = request.OrchestratorUrl
            .Replace("localhost", "host.docker.internal")
            .Replace("127.0.0.1", "host.docker.internal");

        var psi = new ProcessStartInfo
        {
            FileName = "docker",
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
        };

        var containerName = BuildContainerName(request.ProjectId, request.Role);
        var stagingDir = AppendDockerRunArgs(psi, request.RoleConfig, request.Role, containerName);
        AppendDockerEnv(psi, request.McpJson, dockerUrl);
        AppendPiArgs(psi, image, request);
        return (psi, stagingDir, containerName);
    }

    // One deterministic name per (project, role) -- the same granularity PiSessionPool keys
    // sessions by, so the container this launches is the exact one the pool's session owns.
    // Shared by the liveness claim (registered here, before the docker args below carry it)
    // and the --name docker arg, so the two can never drift apart.
    private static string BuildContainerName(Guid projectId, string role) =>
        $"factory-conv-{role}-{projectId:N}";

    // --name/--label mirror TerminalSessionFactory.AppendDockerVolumeArgs so both launch paths
    // are equally visible to AgentContainerStalenessSweeper (it enumerates by
    // ITerminalSessionFactory.ContainerLabel) and equally greppable in an incident -- a
    // deterministic name replaces Docker's random assignment (e.g. "beautiful_dijkstra", the
    // orphan that motivated tracker #50). containerName MUST equal the value already claimed in
    // IActiveAgentContainerRegistry by LaunchAsync -- see BuildContainerName.
    private string? AppendDockerRunArgs(ProcessStartInfo psi, AgentRoleConfig? roleConfig, string role, string containerName)
    {
        var absFactory = System.IO.Path.GetFullPath(_opts.HostWorkingDirectory ?? _opts.WorkingDirectory ?? ".");
        psi.ArgumentList.Add("run");
        psi.ArgumentList.Add("--rm");
        psi.ArgumentList.Add("-i");
        psi.ArgumentList.Add("--name"); psi.ArgumentList.Add(containerName);
        psi.ArgumentList.Add("--label"); psi.ArgumentList.Add(ITerminalSessionFactory.ContainerLabel);
        psi.ArgumentList.Add("--label"); psi.ArgumentList.Add(sessionFactory.StackLabel);
        psi.ArgumentList.Add("--label"); psi.ArgumentList.Add($"factory.role={role}");
        HelperContainerNetwork.AddArgs(psi.ArgumentList, _opts);
        foreach (var host in _opts.ExtraHosts)
            psi.ArgumentList.Add($"--add-host={host}");
        psi.ArgumentList.Add($"--volume={absFactory}:/pkg/factory:ro");
        psi.ArgumentList.Add("--workdir=/home/agent");

        return AppendGeneratedModelsJsonMount(psi, roleConfig);
    }

    // Mounts a per-invocation, DB-generated models.json (custom provider registry) — never the
    // hand-maintained host file, and never the whole ~/.pi/agent/ directory (that would overwrite
    // the container's baked settings.json and wipe the pi-mcp-adapter package registration done
    // at image build). Mirrors TerminalSessionFactory.AppendGeneratedModelsJsonMount (tracker #25):
    // both paths share ModelsJsonStagingWriter for the file handling (owner-only perms, staging
    // dir layout) and PiModelsJsonBuilder for the JSON content, so neither half can drift between
    // the PTY/terminal path and this one-shot/subprocess path.
    // providerKey MUST equal AgentProviderResolver.ResolvePiProvider's output for the same role
    // config — that's what AppendProviderModelArgs below passes as --provider, and a mismatch
    // here reproduces the "Unknown provider" outage tracker #25 exists to prevent.
    private static string? AppendGeneratedModelsJsonMount(ProcessStartInfo psi, AgentRoleConfig? roleConfig)
    {
        var staged = ModelsJsonStagingWriter.Write(roleConfig);
        if (staged is not { } stagedFile) return null;

        psi.ArgumentList.Add($"--volume={stagedFile.HostPath}:/home/agent/.pi/agent/models.json");
        return stagedFile.StagingDir;
    }

    private static void AppendDockerEnv(ProcessStartInfo psi, string mcpJson, string dockerUrl)
    {
        psi.ArgumentList.Add($"--env=PYTHONPATH=/pkg");
        psi.ArgumentList.Add($"--env=ORCHESTRATOR_URL={dockerUrl}");
        psi.ArgumentList.Add($"--env=PI_MCP_JSON={mcpJson}");
        ProcessEnvironmentForwarder.ForwardGithubVars(psi);
    }

    private static void AppendPiArgs(ProcessStartInfo psi, string image, PiLaunchRequest request)
    {
        psi.ArgumentList.Add(image);
        psi.ArgumentList.Add("pi");
        psi.ArgumentList.Add("--mode");
        psi.ArgumentList.Add("rpc");
        psi.ArgumentList.Add("--no-session");
        psi.ArgumentList.Add("--system-prompt");
        psi.ArgumentList.Add(request.SystemPrompt);
        AppendProviderModelArgs(psi, request);
    }

    private static void AppendProviderModelArgs(ProcessStartInfo psi, PiLaunchRequest request)
    {
        if (!string.IsNullOrEmpty(request.Provider))
        { psi.ArgumentList.Add("--provider"); psi.ArgumentList.Add(request.Provider); }
        if (!string.IsNullOrEmpty(request.Model))
        { psi.ArgumentList.Add("--model"); psi.ArgumentList.Add(request.Model); }
    }

    private (ProcessStartInfo Psi, string StagingDir) BuildLocalPsi(PiLaunchRequest request)
    {
        var tmpDir = CreateLocalPsiStagingDir(request.McpJson);
        var psi = new ProcessStartInfo
        {
            FileName = "pi",
            WorkingDirectory = tmpDir,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
        };
        psi.ArgumentList.Add("--mode");
        psi.ArgumentList.Add("rpc");
        psi.ArgumentList.Add("--no-session");
        psi.ArgumentList.Add("--system-prompt");
        psi.ArgumentList.Add(request.SystemPrompt);
        AppendProviderModelArgs(psi, request);
        psi.EnvironmentVariables["ORCHESTRATOR_URL"] = request.OrchestratorUrl;
        psi.EnvironmentVariables["HOME"] = tmpDir;
        ProcessEnvironmentForwarder.ForwardGithubVars(psi);
        return (psi, tmpDir);
    }

    // mcp.json embeds a read-only session token (McpConfigGenerator.BuildEnv) -- the same credential-exposure shape
    // ModelsJsonStagingWriter documents for models.json's apiKey. Owner-only permissions apply
    // here for the same reason, not on a "might someday" assumption.
    private static string CreateLocalPsiStagingDir(string mcpJson)
    {
        var tmpDir = System.IO.Path.Combine(System.IO.Path.GetTempPath(), $"pi-conv-{Guid.NewGuid():N}");
        CreateOwnerOnlyDirectory(tmpDir);
        var piDir = System.IO.Path.Combine(tmpDir, ".pi");
        CreateOwnerOnlyDirectory(piDir);
        var mcpJsonPath = System.IO.Path.Combine(piDir, "mcp.json");
        System.IO.File.WriteAllText(mcpJsonPath, mcpJson);
        RestrictFileToOwner(mcpJsonPath);
        return tmpDir;
    }

    private static void CreateOwnerOnlyDirectory(string path)
    {
        if (OperatingSystem.IsWindows())
        { System.IO.Directory.CreateDirectory(path); return; }
        System.IO.Directory.CreateDirectory(path,
            UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
    }

    private static void RestrictFileToOwner(string path)
    {
        if (OperatingSystem.IsWindows()) return;
        System.IO.File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite);
    }

    private static void AddEnvIfSet(ProcessStartInfo psi, string key)
    {
        var val = Environment.GetEnvironmentVariable(key);
        if (!string.IsNullOrEmpty(val))
            psi.EnvironmentVariables[key] = val;
    }

    // stagingDir holds the generated models.json (or is null for local/no-provider runs) --
    // it is scoped to this one process's lifetime, so disposal is the natural place to reclaim
    // it, the same lifecycle TerminalController uses for its own staging dir (tracker #25).
    // containerName/liveContainers follow the same lifetime: the claim taken in LaunchAsync
    // above is released here, in a finally, so a throwing pipe/kill sequence can never leave
    // a phantom claim that permanently hides a dead container from the staleness sweeper.
    private sealed class ProcessHandle(
        System.Diagnostics.Process proc, string? stagingDir,
        string? containerName, IActiveAgentContainerRegistry liveContainers, RecentLines errors) : IPiProcessHandle
    {
        public TextWriter StandardInput => proc.StandardInput;
        public TextReader StandardOutput => proc.StandardOutput;
        public bool HasExited => proc.HasExited;
        public string RecentErrorOutput => errors.ToString();

        public Task WaitForExitAsync(CancellationToken ct) => proc.WaitForExitAsync(ct);

        public async ValueTask DisposeAsync()
        {
            try { await StopProcessAsync(); }
            finally { if (containerName is not null) liveContainers.Release(containerName); }
        }

        private async Task StopProcessAsync()
        {
            if (!proc.HasExited)
            {
                proc.StandardInput.Close();
                using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
                try { await proc.WaitForExitAsync(cts.Token); }
                catch (OperationCanceledException) { proc.Kill(entireProcessTree: true); }
            }
            proc.Dispose();

            if (stagingDir is not null)
                try { System.IO.Directory.Delete(stagingDir, recursive: true); } catch { /* best-effort cleanup */ }
        }
    }
}
