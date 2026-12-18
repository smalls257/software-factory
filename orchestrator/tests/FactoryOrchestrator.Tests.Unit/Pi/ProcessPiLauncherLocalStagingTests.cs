using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Pi;

[CollectionDefinition(nameof(PiPathMutatingTests), DisableParallelization = true)]
public sealed class PiPathMutatingTests;

// Tracker #67: the non-docker branch of BuildProcessStartInfo creates a real staging dir for
// mcp.json (CreateLocalPsiStagingDir) but the tuple it returned hard-coded the staging-dir slot
// to null. ProcessHandle.DisposeAsync -- the only thing that ever deletes a staging dir -- had
// nothing to delete, so every local-mode launch leaked a temp directory, success path included.
// Same bug shape 3b1d8d5b already fixed on the docker branch: create a resource, forget to hand
// back the handle, cleanup never runs.
//
// This class and its siblings mutate the process-wide PATH env var to steer Process.Start
// resolution (fake/absent "pi"/"docker"). xUnit runs distinct test classes in parallel by
// default, and two classes racing on the same global mutable PATH is a real cross-test data
// race, not a hypothetical -- observed as a spurious failure in
// ProcessPiLauncherContainerLivenessTests once this file's tests started running alongside it.
// PiPathMutatingTests forces every PATH-mutating class into one serialized xUnit collection.
[Collection(nameof(PiPathMutatingTests))]
public sealed class ProcessPiLauncherLocalStagingTests
{
    private const string Role = "intake";

    [Fact]
    public async Task LaunchAsync_LocalMode_DisposalDeletesTheExactStagingDirItLaunchedWith()
    {
        var launcher = BuildLauncher();
        var request = BuildRequest();
        var before = Directory.GetDirectories(Path.GetTempPath(), "pi-conv-*").ToHashSet();

        using var fakePi = new FakeExecutableOnPath("pi");
        var handle = await launcher.LaunchAsync(request, CancellationToken.None);

        var duringLaunch = Directory.GetDirectories(Path.GetTempPath(), "pi-conv-*").ToHashSet();
        Assert.True(duringLaunch.Count > before.Count, "expected LaunchAsync to stage a pi-conv-* dir");

        await handle.DisposeAsync();

        var after = Directory.GetDirectories(Path.GetTempPath(), "pi-conv-*").ToHashSet();
        Assert.Equal(before, after); // disposal must remove the exact dir this launch created
    }

    [Fact]
    public async Task LaunchAsync_LocalProcessStartFails_CleansUpStagingDir()
    {
        var launcher = BuildLauncher();
        var request = BuildRequest();
        var before = Directory.GetDirectories(Path.GetTempPath(), "pi-conv-*").ToHashSet();

        // No fake "pi" on PATH and no real one guaranteed present -- point PATH at a
        // guaranteed-empty dir so Process.Start("pi", ...) provably cannot resolve, the same
        // technique ProcessPiLauncherModelsJsonTests uses for the docker branch's mirror test.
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

        var after = Directory.GetDirectories(Path.GetTempPath(), "pi-conv-*").ToHashSet();
        Assert.Equal(before, after); // no orphaned mcp.json staging dir left behind
    }

    [Fact]
    public void BuildProcessStartInfo_LocalMode_StagesOwnerOnlyMcpJson()
    {
        // mcp.json carries ORCHESTRATOR_API_KEY and, when configured, the raw GitHub App PEM
        // (McpConfigGenerator.BuildEnv) -- a real credential, not a hypothetical one. It gets
        // the same owner-only treatment ModelsJsonStagingWriter applies to models.json's apiKey.
        var launcher = BuildLauncher();
        var (_, stagingDir) = launcher.BuildProcessStartInfoWithStagingDirForTest(BuildRequest());
        try
        {
            Assert.NotNull(stagingDir);
            var mcpJsonPath = Path.Combine(stagingDir!, ".pi", "mcp.json");
            Assert.True(File.Exists(mcpJsonPath));

            if (OperatingSystem.IsWindows()) return;
            var mode = File.GetUnixFileMode(mcpJsonPath);
            Assert.Equal(UnixFileMode.UserRead | UnixFileMode.UserWrite, mode);
        }
        finally
        {
            if (stagingDir is not null) Directory.Delete(stagingDir, recursive: true);
        }
    }

    // Regression guard: the docker branch's tuple plumbing (BuildDockerPsi) must be unaffected
    // by reshaping the local branch's return path (BuildLocalPsi) in the same method.
    [Fact]
    public async Task LaunchAsync_DockerMode_StillOwnsStagingDirAfterLocalBranchFix()
    {
        var registry = new ActiveAgentContainerRegistry();
        var launcher = BuildDockerLauncher(registry);
        var request = BuildDockerRequest(out var expectedContainerName);

        using var fakeDocker = new FakeExecutableOnPath("docker");
        var handle = await launcher.LaunchAsync(request, CancellationToken.None);
        try
        {
            Assert.True(registry.IsLive(expectedContainerName));
        }
        finally
        {
            await handle.DisposeAsync();
        }

        Assert.False(registry.IsLive(expectedContainerName));
    }

    private static ProcessPiLauncher BuildLauncher() => new(
        Options.Create(new PiConversationOptions { WorkingDirectory = "/app/factory" }),
        new ActiveAgentContainerRegistry(),
        new FakeTerminalSessionFactory(),
        NullLogger<ProcessPiLauncher>.Instance);

    private static PiLaunchRequest BuildRequest() => new(
        Guid.NewGuid(), Role, "system prompt", """{"mcpServers":{}}""", "http://localhost:8080",
        Provider: null, Model: null, RoleConfig: null);

    private static ProcessPiLauncher BuildDockerLauncher(IActiveAgentContainerRegistry registry) => new(
        Options.Create(new PiConversationOptions
        {
            WorkingDirectory = "/app/factory",
            HostWorkingDirectory = "/fixed/host/factory",
            RoleDockerImages = new Dictionary<string, string> { ["architect"] = "factory-agent:latest" },
        }),
        registry,
        new FakeTerminalSessionFactory(),
        NullLogger<ProcessPiLauncher>.Instance);

    private static PiLaunchRequest BuildDockerRequest(out string expectedContainerName)
    {
        var projectId = Guid.NewGuid();
        expectedContainerName = ProcessPiLauncher.BuildContainerNameForTest(projectId, "architect");
        return new(
            projectId, "architect", "system prompt", """{"mcpServers":{}}""", "http://localhost:8080",
            Provider: null, Model: null, RoleConfig: null);
    }

    // Stands a fake executable at the front of PATH so LaunchAsync's Process.Start succeeds
    // without the real binary -- it just echoes stdin back so the process stays alive until
    // DisposeAsync closes stdin. Mirrors FakeDockerOnPath in
    // ProcessPiLauncherContainerLivenessTests, generalized to the executable name under test.
    private sealed class FakeExecutableOnPath : IDisposable
    {
        private readonly string _dir;
        private readonly string? _originalPath;

        public FakeExecutableOnPath(string executableName)
        {
            _dir = Path.Combine(Path.GetTempPath(), $"fake-{executableName}-{Guid.NewGuid():N}");
            Directory.CreateDirectory(_dir);
            var scriptPath = Path.Combine(_dir, executableName);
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
