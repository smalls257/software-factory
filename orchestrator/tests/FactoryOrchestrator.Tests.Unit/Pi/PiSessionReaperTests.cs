using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Tests.Unit.Pi.Fakes;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Pi;

public sealed class PiSessionReaperTests
{
    [Fact]
    public async Task TickAsync_EvictsSessionsIdleLongerThanProjectTimeout()
    {
        var projectId = Guid.NewGuid();
        var launcher = new FakePiProcessLauncher();
        var settings = new StubSettings(poolCap: 5, idle: TimeSpan.FromMilliseconds(50));
        var pool = new PiSessionPool(launcher, settings, NullLoggerFactory.Instance);

        await pool.GetOrCreateAsync(projectId, "helper",
            new PiLaunchRequest(projectId, "helper", "p", "{}", "url", null, null), default);
        await Task.Delay(120);  // wait past 50ms idle timeout

        var reaper = new PiSessionReaper(pool, settings, NullLogger<PiSessionReaper>.Instance);
        var evicted = await reaper.TickAsync(default);

        Assert.Equal(1, evicted);
        Assert.True(launcher.Handles[0].HasExited);
    }

    [Fact]
    public async Task TickAsync_DoesNotEvictRecentlyUsedSessions()
    {
        var projectId = Guid.NewGuid();
        var launcher = new FakePiProcessLauncher();
        var settings = new StubSettings(poolCap: 5, idle: TimeSpan.FromMinutes(30));
        var pool = new PiSessionPool(launcher, settings, NullLoggerFactory.Instance);

        await pool.GetOrCreateAsync(projectId, "helper",
            new PiLaunchRequest(projectId, "helper", "p", "{}", "url", null, null), default);

        var reaper = new PiSessionReaper(pool, settings, NullLogger<PiSessionReaper>.Instance);
        var evicted = await reaper.TickAsync(default);

        Assert.Equal(0, evicted);
        Assert.False(launcher.Handles[0].HasExited);
    }

    private sealed class StubSettings(int poolCap, TimeSpan idle) : IProjectPoolSettingsRepository
    {
        public Task<ProjectPoolSettings> GetAsync(Guid projectId, CancellationToken ct) =>
            Task.FromResult(new ProjectPoolSettings(poolCap, idle));
    }
}
