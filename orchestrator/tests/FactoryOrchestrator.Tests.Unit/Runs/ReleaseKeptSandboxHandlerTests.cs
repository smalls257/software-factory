using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public sealed class ReleaseKeptSandboxHandlerTests
{
    private const string Name = "octo-factory-abc123";
    private readonly InMemoryRuns _runs = new();
    private readonly StubStore _store = new();
    private readonly StubHost _host = new();
    private readonly ClockAt _clock = new(DateTimeOffset.Parse("2026-12-17T12:00:00Z"));
    private readonly ReleaseKeptSandboxHandler _sut;

    public ReleaseKeptSandboxHandlerTests() =>
        _sut = new ReleaseKeptSandboxHandler(_runs, _store, _host, _clock, NullLogger<ReleaseKeptSandboxHandler>.Instance);

    [Fact]
    public async Task ReleasingAKeptSandbox_DeletesItAndClearsTheRun()
    {
        var run = KeptRun();

        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(run.Id), default);

        Assert.Equal(new ReleasedSandbox(Name, SandboxRelease.Deleted), result.Value);
        Assert.Equal([Name], _host.Released);
        Assert.Equal([(run.Id, Name)], _store.Cleared);
    }

    [Fact]
    public async Task ReleasingAnAlreadyDeletedSandbox_ReportsAlreadyGoneAndClearsTheRun()
    {
        var run = KeptRun();
        _host.Answer = Result.Success<SandboxRelease, string>(SandboxRelease.AlreadyGone);

        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(run.Id), default);

        Assert.Equal(SandboxRelease.AlreadyGone, result.Value.Outcome);
        Assert.Equal([(run.Id, Name)], _store.Cleared);
    }

    [Fact]
    public async Task WhenTheHostRefuses_TheRunStillShowsTheSandbox()
    {
        var run = KeptRun();
        _host.Answer = Result.Failure<SandboxRelease, string>("GitHub answered 403");

        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(run.Id), default);

        Assert.Equal(new ReleaseFailure(ReleaseFailureKind.HostRefused, "GitHub answered 403"), result.Error);
        Assert.Empty(_store.Cleared);
    }

    [Fact]
    public async Task NotVisibleBeforeTheKeepExpires_IsRefusedAndTheRecordStays_WrongAccountCase()
    {
        var run = KeptRun();
        _host.Answer = Result.Success<SandboxRelease, string>(SandboxRelease.NotVisible);

        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(run.Id), default);

        Assert.Equal(ReleaseFailureKind.HostRefused, result.Error.Kind);
        Assert.Contains("not found for the orchestrator token's account", result.Error.Detail);
        Assert.Contains("different account", result.Error.Detail);
        Assert.Empty(_store.Cleared);
    }

    [Fact]
    public async Task NotVisibleAfterTheKeepExpired_MeansItWasDeletedOnScheduleAndClearsTheRun()
    {
        var run = KeptRun();
        _host.Answer = Result.Success<SandboxRelease, string>(SandboxRelease.NotVisible);
        _clock.Now = _store.Kept[run.Id].ExpiresAt.AddMinutes(1);

        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(run.Id), default);

        Assert.Equal(SandboxRelease.AlreadyGone, result.Value.Outcome);
        Assert.Equal([(run.Id, Name)], _store.Cleared);
    }

    [Fact]
    public async Task ARunWithNothingKept_IsRefusedWithoutCallingTheHost()
    {
        var run = _runs.AddRun(RunStatus.Failed);

        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(run.Id), default);

        Assert.Equal(ReleaseFailureKind.NothingKept, result.Error.Kind);
        Assert.Empty(_host.Released);
    }

    [Fact]
    public async Task AnUnknownRun_IsNotFound()
    {
        var result = await _sut.Handle(new ReleaseKeptSandboxCommand(Guid.NewGuid()), default);

        Assert.Equal(ReleaseFailureKind.RunNotFound, result.Error.Kind);
        Assert.Empty(_host.Released);
    }

    private Run KeptRun()
    {
        var run = _runs.AddRun(RunStatus.Failed);
        _store.Kept[run.Id] = new KeptSandbox(Name, _clock.Now.AddHours(5));
        return run;
    }

    private sealed class ClockAt(DateTimeOffset now) : TimeProvider
    {
        public DateTimeOffset Now { get; set; } = now;
        public override DateTimeOffset GetUtcNow() => Now;
    }

    private sealed class StubStore : IKeptSandboxStore
    {
        public Dictionary<Guid, KeptSandbox> Kept { get; } = [];
        public List<(Guid RunId, string Name)> Cleared { get; } = [];

        public Task<Maybe<KeptSandbox>> FindAsync(Guid runId, CancellationToken ct = default) =>
            Task.FromResult(Kept.TryGetValue(runId, out var kept) ? Maybe.From(kept) : Maybe<KeptSandbox>.None);

        public Task ClearAsync(Guid runId, string name, CancellationToken ct = default)
        {
            Cleared.Add((runId, name));
            return Task.CompletedTask;
        }
    }

    private sealed class StubHost : IKeptSandboxHost
    {
        public Result<SandboxRelease, string> Answer { get; set; } = Result.Success<SandboxRelease, string>(SandboxRelease.Deleted);
        public List<string> Released { get; } = [];

        public Task<Result<SandboxRelease, string>> ReleaseAsync(Guid runId, KeptSandbox kept, CancellationToken ct = default)
        {
            Released.Add(kept.Name);
            return Task.FromResult(Answer);
        }
    }
}
