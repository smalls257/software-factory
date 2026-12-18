using System.Text.Json;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class WorkerCycleMapperTests
{
    private static JsonElement Json(string raw)
    {
        using var doc = JsonDocument.Parse(raw);
        return doc.RootElement.Clone();
    }

    [Fact]
    public void CheckpointMapper_RejectsStateThatIsNotAJsonObject()
    {
        var body = new CheckpointBody(WorkerFixtures.Token, "coder", "ok", null,
            WorkerFixtures.Expiry, WorkerFixtures.Expiry, null, null, null, Json("[1,2]"), null);

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body);

        Assert.True(mapped.IsFailure);
        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
    }

    [Fact]
    public void CheckpointMapper_RejectsMetadataThatIsNotAJsonObject()
    {
        var body = new CheckpointBody(WorkerFixtures.Token, "coder", "ok", null,
            WorkerFixtures.Expiry, WorkerFixtures.Expiry, null, Json("\"bad\""), null, Json("{}"), null);

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body);

        Assert.True(mapped.IsFailure);
        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
    }

    [Fact]
    public void SuspendGateMapper_RejectsStateThatIsNotAJsonObject()
    {
        var body = new SuspendGateBody(WorkerFixtures.Token, "human_gate", Json("42"), null, null);

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body);

        Assert.True(mapped.IsFailure);
        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
    }

    [Fact]
    public void CompleteMapper_RejectsOutputsThatAreNotAJsonObject()
    {
        var body = new CompleteBody(WorkerFixtures.Token, "ok", null, null, "END", Json("[]"), null, null, 0);

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body, Now);

        Assert.True(mapped.IsFailure);
        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
    }

    [Fact]
    public void CompleteResponse_MapsContinueAndStopDistinctly()
    {
        var cont = WorkerCycleMapper.ToCompleteResponse(new CycleCompletion.ContinuedAsNew(2));
        var stop = WorkerCycleMapper.ToCompleteResponse(new CycleCompletion.LoopStopped(RunStatus.Failed, "cycle_failed", []));

        Assert.Equal("continue", cont.Decision);
        Assert.Equal(2, cont.NextCycle);
        Assert.Equal("stop", stop.Decision);
        Assert.Equal("failed", stop.FinalStatus);
        Assert.Equal("cycle_failed", stop.Reason);
    }

    [Theory]
    [InlineData(true, ",\"kept_sandbox_recorded\":true")]
    [InlineData(false, ",\"kept_sandbox_recorded\":false")]
    [InlineData(null, "")]
    public void CompleteResponse_OnTheWire_SaysWhetherAReportedKeptSandboxWasRecorded(bool? recorded, string expectedField)
    {
        var stop = WorkerCycleMapper.ToCompleteResponse(new CycleCompletion.LoopStopped(RunStatus.Failed, "cycle_failed", [], recorded));

        var wire = JsonSerializer.Serialize(stop);

        Assert.Equal($"{{\"decision\":\"stop\",\"next_cycle\":null,\"final_status\":\"failed\",\"reason\":\"cycle_failed\"{expectedField}}}", wire);
    }

    private static readonly DateTimeOffset Now = new(2026, 12, 17, 14, 30, 0, TimeSpan.Zero);

    private static CompleteBody FailedBodyKeeping(KeptSandboxBody? kept) =>
        new(WorkerFixtures.Token, "failed", "boom", null, null, Json("{}"), null, null, 0, kept);

    [Fact]
    public void CompleteBody_WithKeptSandbox_MapsNameAndUtcExpiry()
    {
        var offsetExpiry = Now.AddHours(24).ToOffset(TimeSpan.FromHours(2));
        var body = FailedBodyKeeping(new KeptSandboxBody("octo-factory-abc123", offsetExpiry));

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body, Now);

        var kept = mapped.Value.KeptSandbox!;
        Assert.Equal("octo-factory-abc123", kept.Name);
        Assert.Equal(TimeSpan.Zero, kept.ExpiresAt.Offset);
        Assert.Equal(Now.AddHours(24), kept.ExpiresAt);
    }

    [Theory]
    [InlineData("my/dev-codespace")]
    [InlineData("name?x=1")]
    [InlineData("..")]
    [InlineData("has space")]
    public void CompleteBody_WithAKeptSandboxNameThatIsNotASafePathSegment_IsInvalidRequest(string unsafeName)
    {
        var body = FailedBodyKeeping(new KeptSandboxBody(unsafeName, Now.AddHours(24)));

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body, Now);

        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
        Assert.Contains("kept_sandbox.name", mapped.Error.Detail);
    }

    [Fact]
    public void CompleteBody_WithAKeptSandboxExpiringYearsOut_IsInvalidRequest()
    {
        var body = FailedBodyKeeping(new KeptSandboxBody("octo-factory-abc123", Now.AddYears(3)));

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body, Now);

        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
        Assert.Contains("expires_at", mapped.Error.Detail);
    }

    [Fact]
    public void CompleteBody_WithoutKeptSandbox_MapsNone()
    {
        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, FailedBodyKeeping(null), Now);

        Assert.True(mapped.IsSuccess);
        Assert.Null(mapped.Value.KeptSandbox);
    }

    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    public void CompleteBody_WithBlankKeptSandboxName_IsInvalidRequest(string blankName)
    {
        var body = FailedBodyKeeping(new KeptSandboxBody(blankName, Now.AddHours(24)));

        var mapped = WorkerCycleMapper.ToRequest(WorkerFixtures.RunId, 0, body, Now);

        Assert.True(mapped.IsFailure);
        Assert.Equal(LeaseFailureKind.InvalidRequest, mapped.Error.Kind);
    }

    [Fact]
    public void CompleteBody_OnTheWire_ReadsSnakeCaseKeptSandbox()
    {
        const string wire = """
            {"lease_token":"00000000-0000-0000-0000-000000000001","outcome":"failed","outputs":{},"dropped_events":0,
             "kept_sandbox":{"name":"octo-1","expires_at":"2026-12-18T14:30:00Z"}}
            """;

        var body = JsonSerializer.Deserialize<CompleteBody>(wire)!;

        Assert.Equal("octo-1", body.KeptSandbox!.Name);
        Assert.Equal(new DateTimeOffset(2026, 12, 18, 14, 30, 0, TimeSpan.Zero), body.KeptSandbox.ExpiresAt);
    }
}
