using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

/// <summary>
/// Orphaned agent containers (WebSocket dropped abnormally, browser closed, orchestrator
/// restarted mid-session) never get reclaimed by the Temporal sandbox sweep -- that sweep
/// filters on label=factory.sandbox=true and cannot see factory.agent=true containers.
/// This sweeper is the only reclaim path for interactive PTY session containers.
/// </summary>
public sealed class AgentContainerStalenessSweeperTests
{
    private static readonly AgentContainerSweepOptions Options = new() { GraceMinutes = 30 };

    [Fact]
    public async Task TickAsync_KillsOrphanedContainerOlderThanGrace()
    {
        var sessionFactory = new StubTerminalSessionFactory([
            Container("factory-architect-abc123", "architect", ageMinutes: 45)
        ]);
        var registry = new StubActiveSessionRegistry(); // no live session claims it
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(1, reclaimed);
        Assert.Contains("factory-architect-abc123", sessionFactory.KilledIds);
        Assert.Contains(logger.Entries, e =>
            e.Level == LogLevel.Warning &&
            e.Message.Contains("factory-architect-abc123") &&
            e.Message.Contains("architect"));
    }

    [Fact]
    public async Task TickAsync_NeverKillsContainerWithLiveSession()
    {
        var sessionFactory = new StubTerminalSessionFactory([
            Container("factory-architect-live01", "architect", ageMinutes: 120)
        ]);
        var registry = new StubActiveSessionRegistry("factory-architect-live01");
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(0, reclaimed);
        Assert.Empty(sessionFactory.KilledIds);
    }

    [Fact]
    public async Task TickAsync_SparesOrphanYoungerThanGrace()
    {
        var sessionFactory = new StubTerminalSessionFactory([
            Container("factory-intake-new01", "intake", ageMinutes: 5)
        ]);
        var registry = new StubActiveSessionRegistry(); // no live session -- but still within grace
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(0, reclaimed);
        Assert.Empty(sessionFactory.KilledIds);
    }

    [Fact]
    public async Task TickAsync_SparesContainerWithUnparseableCreatedAt_AndLogsWarning()
    {
        var sessionFactory = new StubTerminalSessionFactory([
            ContainerWithUnparseableDate("factory-architect-badclock", "architect", raw: "not-a-timestamp")
        ]);
        var registry = new StubActiveSessionRegistry(); // no live session claims it
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(0, reclaimed);
        Assert.Empty(sessionFactory.KilledIds);
        Assert.Contains(logger.Entries, e =>
            e.Level == LogLevel.Warning &&
            e.Message.Contains("factory-architect-badclock") &&
            e.Message.Contains("architect") &&
            e.Message.Contains("not-a-timestamp"));
    }

    [Fact]
    public async Task TickAsync_SkipsUnparseableRow_ButStillReclaimsGenuineOrphanInSameBatch()
    {
        var sessionFactory = new StubTerminalSessionFactory([
            ContainerWithUnparseableDate("factory-architect-badclock", "architect", raw: "garbage"),
            Container("factory-intake-orphan99", "intake", ageMinutes: 45)
        ]);
        var registry = new StubActiveSessionRegistry(); // neither container has a live session
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(1, reclaimed);
        Assert.DoesNotContain("factory-architect-badclock", sessionFactory.KilledIds);
        Assert.Contains("factory-intake-orphan99", sessionFactory.KilledIds);
    }

    [Fact]
    public async Task TickAsync_OrphanedConversationContainerPastGrace_IsReclaimed()
    {
        // Same reclaim path, exercised with a ProcessPiLauncher-style deterministic name
        // (factory-conv-{role}-{projectId}) rather than the terminal path's naming --
        // the sweeper doesn't care which launcher produced the container, only the label,
        // liveness, and age, which is exactly what this pins.
        var sessionFactory = new StubTerminalSessionFactory([
            Container($"factory-conv-architect-{Guid.NewGuid():N}", "architect", ageMinutes: 45)
        ]);
        var registry = new StubActiveSessionRegistry(); // no live conversation claims it
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(1, reclaimed);
        Assert.Single(sessionFactory.KilledIds);
    }

    [Fact]
    public async Task TickAsync_OneContainerThrowingOnKill_DoesNotStopTheRestOfTheBatch()
    {
        var sessionFactory = new StubTerminalSessionFactory(
            [
                Container("factory-architect-throws", "architect", ageMinutes: 45),
                Container("factory-intake-orphan99", "intake", ageMinutes: 45),
            ],
            idsThatThrowOnKill: "factory-architect-throws");
        var registry = new StubActiveSessionRegistry(); // neither container has a live session
        var logger = new CapturingLogger<AgentContainerStalenessSweeper>();
        var sweeper = new AgentContainerStalenessSweeper(
            sessionFactory, registry, Microsoft.Extensions.Options.Options.Create(Options), logger);

        var reclaimed = await sweeper.TickAsync(default);

        Assert.Equal(1, reclaimed);
        Assert.Contains("factory-intake-orphan99", sessionFactory.KilledIds);
        Assert.Contains(logger.Entries, e =>
            e.Level == LogLevel.Error && e.Message.Contains("factory-architect-throws"));
    }

    private static AgentContainerInfo Container(string name, string role, int ageMinutes)
    {
        var createdAt = DateTimeOffset.UtcNow.AddMinutes(-ageMinutes);
        return new(Id: name, Name: name, Role: role, Status: "Up", RunningFor: $"{ageMinutes} minutes ago",
            CreatedAt: createdAt, RawCreatedAt: createdAt.ToString("yyyy-MM-dd HH:mm:ss zzz"));
    }

    private static AgentContainerInfo ContainerWithUnparseableDate(string name, string role, string raw) =>
        new(Id: name, Name: name, Role: role, Status: "Up", RunningFor: "unknown",
            CreatedAt: null, RawCreatedAt: raw);

    // ── Stubs: real-shaped test doubles, no call-count assertions ──────────────────────

    private sealed class StubTerminalSessionFactory(
        IReadOnlyList<AgentContainerInfo> containers, params string[] idsThatThrowOnKill)
        : ITerminalSessionFactory
    {
        public readonly List<string> KilledIds = [];
        private readonly HashSet<string> _throwOnKill = [.. idsThatThrowOnKill];

        public string StackLabel => "factory.stack=live";

        public (System.Diagnostics.ProcessStartInfo Psi, string? StagingDir) BuildProcessStartInfo(
            string role, Guid conversationId, int cols, int rows,
            AgentRoleConfig? roleConfig, Project? project, string? containerName) =>
            throw new NotSupportedException("Not exercised by sweeper tests");

        public int CountRunningAgentContainers() => containers.Count;

        public AgentContainerKillResult KillAgentContainer(string nameOrId)
        {
            // Real ITerminalSessionFactory.KillAgentContainer swallows docker failures
            // internally, but a bad row could still throw before reaching docker (e.g. a null
            // ref in a future refactor) -- the sweeper must not assume it never will.
            if (_throwOnKill.Contains(nameOrId)) throw new InvalidOperationException($"simulated docker failure killing {nameOrId}");
            KilledIds.Add(nameOrId);
            return AgentContainerKillResult.Removed;
        }

        public IEnumerable<AgentContainerInfo> ListAgentContainers() => containers;
    }

    private sealed class StubActiveSessionRegistry(params string[] liveContainerNames)
        : IActiveAgentContainerRegistry
    {
        private readonly HashSet<string> _live = [.. liveContainerNames];
        public void Claim(string containerName) => _live.Add(containerName);
        public void Release(string containerName) => _live.Remove(containerName);
        public bool IsLive(string containerName) => _live.Contains(containerName);
    }

    private sealed class CapturingLogger<T> : ILogger<T>
    {
        public readonly List<(LogLevel Level, string Message)> Entries = [];

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(
            LogLevel logLevel, EventId eventId, TState state, Exception? exception,
            Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, formatter(state, exception)));
    }
}
