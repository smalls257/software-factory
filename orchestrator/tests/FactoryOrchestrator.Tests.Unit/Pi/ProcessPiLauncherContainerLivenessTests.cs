using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Pi;

// Tracker #50: ProcessPiLauncher (the launcher behind PiSessionPool / ConversationProcessManager,
// i.e. intake/architect/project-lead conversations) applied no --name and no label, so
// AgentContainerStalenessSweeper structurally could not see -- and therefore could not protect --
// these containers. Before the sweeper is ever allowed to see them (that lands separately, once
// --label is added), the launcher must already be claiming/releasing liveness correctly: get the
// ordering backwards and the first sweep past grace kills a live architect conversation mid-thread.
// Env-mutating tests below (PATH override) share ProcessPiLauncherLocalStagingTests'
// PiPathMutatingTests collection to avoid racing other classes on the same global PATH var.
[Collection(nameof(PiPathMutatingTests))]
public sealed class ProcessPiLauncherContainerLivenessTests
{
    private const string Role = "architect";
    private const string DockerImage = "factory-agent:latest";

    [Fact]
    public async Task LaunchAsync_DockerMode_ClaimsDeterministicNameUntilDisposed()
    {
        var projectId = Guid.NewGuid();
        var expectedName = ProcessPiLauncher.BuildContainerNameForTest(projectId, Role);
        var registry = new ActiveAgentContainerRegistry();
        var launcher = BuildLauncher(registry);
        var request = BuildRequest(projectId);

        using var fakeDocker = new FakeDockerOnPath();
        var handle = await launcher.LaunchAsync(request, CancellationToken.None);
        try
        {
            // The claim must exist for the whole lifetime of the process this handle owns --
            // that is the entire point: a sweep tick landing here must see it as live.
            Assert.True(registry.IsLive(expectedName));
        }
        finally
        {
            await handle.DisposeAsync();
        }

        // Released in DisposeAsync's finally so an abnormal exit can't leave a phantom claim
        // that permanently hides a dead container from the sweeper.
        Assert.False(registry.IsLive(expectedName));
    }

    // I2: docker run --rm -i (no -t) doesn't reliably stop the container when the
    // docker CLI client dies (StopProcessAsync only kills the CLI process, not the
    // daemon-side container) -- so a leaked container can hold this launch's
    // deterministic --name until the 30-minute staleness sweeper reclaims it, and
    // every launch in between fails "name already in use". The launcher must
    // pre-kill its own deterministic name before claiming/starting, exactly as
    // TerminalController already does for PTY sessions.
    [Fact]
    public async Task LaunchAsync_DockerMode_KillsLeakedContainerHoldingItsNameBeforeLaunching()
    {
        var projectId = Guid.NewGuid();
        var expectedName = ProcessPiLauncher.BuildContainerNameForTest(projectId, Role);
        var sessionFactory = new FakeTerminalSessionFactory();
        var launcher = BuildLauncher(new ActiveAgentContainerRegistry(), sessionFactory);
        var request = BuildRequest(projectId);

        using var fakeDocker = new FakeDockerOnPath();
        var handle = await launcher.LaunchAsync(request, CancellationToken.None);
        try
        {
            Assert.Contains(expectedName, sessionFactory.KilledContainers);
        }
        finally
        {
            await handle.DisposeAsync();
        }
    }

    [Fact]
    public async Task LaunchAsync_DockerProcessStartFails_ReleasesClaimRatherThanLeakingIt()
    {
        var projectId = Guid.NewGuid();
        var expectedName = ProcessPiLauncher.BuildContainerNameForTest(projectId, Role);
        var registry = new ActiveAgentContainerRegistry();
        var launcher = BuildLauncher(registry);
        var request = BuildRequest(projectId);

        var emptyPathDir = Path.Combine(Path.GetTempPath(), $"empty-path-{Guid.NewGuid():N}");
        Directory.CreateDirectory(emptyPathDir);
        var originalPath = Environment.GetEnvironmentVariable("PATH");
        Environment.SetEnvironmentVariable("PATH", emptyPathDir);
        try
        {
            await Assert.ThrowsAnyAsync<Exception>(() => launcher.LaunchAsync(request, CancellationToken.None));
        }
        finally
        {
            Environment.SetEnvironmentVariable("PATH", originalPath);
            Directory.Delete(emptyPathDir, recursive: true);
        }

        // A launch that never produced a handle must not leave a claim nobody can ever release.
        Assert.False(registry.IsLive(expectedName));
    }

    private static ProcessPiLauncher BuildLauncher(
        IActiveAgentContainerRegistry registry, ITerminalSessionFactory? sessionFactory = null) => new(
        Options.Create(new PiConversationOptions
        {
            WorkingDirectory = "/app/factory",
            HostWorkingDirectory = "/fixed/host/factory",
            RoleDockerImages = new Dictionary<string, string> { [Role] = DockerImage },
        }),
        registry,
        sessionFactory ?? new FakeTerminalSessionFactory(),
        NullLogger<ProcessPiLauncher>.Instance);

    private static PiLaunchRequest BuildRequest(Guid projectId) => new(
        projectId, Role, "system prompt", """{"mcpServers":{}}""", "http://localhost:8080",
        Provider: null, Model: null, RoleConfig: null);

    // Stands a fake "docker" script at the front of PATH so LaunchAsync's Process.Start("docker", ...)
    // succeeds without a real Docker daemon -- it just echoes stdin back so the process stays alive
    // until DisposeAsync closes stdin, the same shape a real long-lived `docker run -i` process has.
    private sealed class FakeDockerOnPath : IDisposable
    {
        private readonly string _dir;
        private readonly string? _originalPath;

        public FakeDockerOnPath()
        {
            _dir = Path.Combine(Path.GetTempPath(), $"fake-docker-{Guid.NewGuid():N}");
            Directory.CreateDirectory(_dir);
            var scriptPath = Path.Combine(_dir, "docker");
            File.WriteAllText(scriptPath, "#!/bin/sh\ncat\n");
            File.SetUnixFileMode(scriptPath,
                UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute |
                UnixFileMode.GroupRead | UnixFileMode.GroupExecute |
                UnixFileMode.OtherRead | UnixFileMode.OtherExecute);

            _originalPath = Environment.GetEnvironmentVariable("PATH");
            Environment.SetEnvironmentVariable("PATH", $"{_dir}:{_originalPath}");
        }

        public void Dispose()
        {
            Environment.SetEnvironmentVariable("PATH", _originalPath);
            try { Directory.Delete(_dir, recursive: true); } catch { /* best-effort cleanup */ }
        }
    }
}
