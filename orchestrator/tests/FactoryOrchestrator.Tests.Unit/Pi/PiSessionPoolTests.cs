using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Pi;

public sealed class PiSessionPoolTests
{
    private readonly Guid _projectId = Guid.NewGuid();
    private readonly FakePiProcessLauncher _launcher = new();

    [Fact]
    public async Task GetOrCreateAsync_ReusesSession_ForSameProjectAndRole()
    {
        var pool = NewPool(poolCap: 5);
        var first = await pool.GetOrCreateAsync(_projectId, "helper", StubRequest("helper"), default);
        var second = await pool.GetOrCreateAsync(_projectId, "helper", StubRequest("helper"), default);

        Assert.Same(first, second);
        Assert.Single(_launcher.Launches);
    }

    [Fact]
    public async Task GetOrCreateAsync_LaunchesSeparateSessions_ForDifferentRoles()
    {
        var pool = NewPool(poolCap: 5);
        await pool.GetOrCreateAsync(_projectId, "helper", StubRequest("helper"), default);
        await pool.GetOrCreateAsync(_projectId, "architect", StubRequest("architect"), default);
        Assert.Equal(2, _launcher.Launches.Count);
    }

    [Fact]
    public async Task GetOrCreateAsync_EvictsLruSession_WhenAtCap()
    {
        var pool = NewPool(poolCap: 2);
        await pool.GetOrCreateAsync(_projectId, "a", StubRequest("a"), default);
        await Task.Delay(15);
        await pool.GetOrCreateAsync(_projectId, "b", StubRequest("b"), default);
        await Task.Delay(15);
        await pool.GetOrCreateAsync(_projectId, "c", StubRequest("c"), default);  // evicts "a"

        Assert.Equal(3, _launcher.Launches.Count);
        Assert.True(_launcher.Handles[0].HasExited, "oldest session (a) must be disposed on eviction");
    }

    [Fact]
    public async Task EvictWhereAsync_DisposesAndRemovesMatching()
    {
        var pool = NewPool(poolCap: 5);
        await pool.GetOrCreateAsync(_projectId, "x", StubRequest("x"), default);
        await pool.GetOrCreateAsync(_projectId, "y", StubRequest("y"), default);

        var evicted = await pool.EvictWhereAsync(s => s.Role == "x");

        Assert.Equal(1, evicted);
        Assert.True(_launcher.Handles[0].HasExited);
        Assert.False(_launcher.Handles[1].HasExited);
    }

    private PiSessionPool NewPool(int poolCap) =>
        new(_launcher, new StubSettings(poolCap), NullLoggerFactory.Instance);

    private PiLaunchRequest StubRequest(string role) => new(
        ProjectId: _projectId, Role: role, SystemPrompt: "stub",
        McpJson: "{}", OrchestratorUrl: "http://localhost", Provider: null, Model: null);

    private sealed class StubSettings(int poolCap) : IProjectPoolSettingsRepository
    {
        public Task<ProjectPoolSettings> GetAsync(Guid projectId, CancellationToken ct) =>
            Task.FromResult(new ProjectPoolSettings(poolCap, TimeSpan.FromMinutes(30)));
    }
}
