using System.Text.Json;
using FactoryOrchestrator.Api.Hubs;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.SignalR;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Services;

public class EventBridgeServiceTests
{
    private readonly IEventBus _eventBus = Substitute.For<IEventBus>();
    private readonly IRunRepository _runs = Substitute.For<IRunRepository>();
    private readonly IAttentionRepository _attention = Substitute.For<IAttentionRepository>();
    private readonly IQualityRepository _quality = Substitute.For<IQualityRepository>();
    private readonly IHubContext<RunHub> _hubContext = Substitute.For<IHubContext<RunHub>>();
    private readonly IHubClients _hubClients = Substitute.For<IHubClients>();
    private readonly IClientProxy _clientProxy = Substitute.For<IClientProxy>();

    public EventBridgeServiceTests()
    {
        _hubContext.Clients.Returns(_hubClients);
        _hubClients.Group(Arg.Any<string>()).Returns(_clientProxy);
    }

    private EventBridgeService BuildSut() =>
        new(_eventBus, _runs, _attention, _quality, _hubContext, NullLogger<EventBridgeService>.Instance);

    [Fact]
    public async Task PushNodeStatusAsync_IncludesEdgeContextFromPayload()
    {
        // Arrange: payload includes edge context fields published by the Python pipeline
        var payloadJson = """
        {
            "node": "coder",
            "next_node": "reviewer",
            "edge_condition": "no error",
            "edge_style": "default"
        }
        """;
        var evt = new FactoryEvent(
            EventTypes.NodeCompleted,
            "run-123",
            JsonDocument.Parse(payloadJson),
            DateTime.UtcNow);

        // Act
        await BuildSut().DispatchForTestAsync(evt);

        // Assert: SignalR payload forwarded all four fields
        var calls = _clientProxy.ReceivedCalls().ToList();
        Assert.Contains(calls, c =>
            c.GetMethodInfo().Name == "SendCoreAsync" &&
            c.GetArguments()[0] is string method && method == "NodeStatusChanged" &&
            c.GetArguments()[1] is object[] args &&
            args.Length > 0 &&
            ContainsEdgeContext(args[0]));
    }

    [Fact]
    public async Task PushNodeStatusAsync_MissingEdgeContext_DefaultsToEmptyStrings()
    {
        // Arrange: payload without edge context — older events that predate edge metadata
        var payloadJson = """{"node": "coder"}""";
        var evt = new FactoryEvent(
            EventTypes.NodeCompleted,
            "run-456",
            JsonDocument.Parse(payloadJson),
            DateTime.UtcNow);

        // Act
        await BuildSut().DispatchForTestAsync(evt);

        // Assert: method still fires with empty-string defaults for edge fields
        var calls = _clientProxy.ReceivedCalls().ToList();
        Assert.Contains(calls, c =>
            c.GetMethodInfo().Name == "SendCoreAsync" &&
            c.GetArguments()[0] is string method && method == "NodeStatusChanged" &&
            c.GetArguments()[1] is object[] args &&
            args.Length > 0 &&
            ContainsEmptyEdgeDefaults(args[0]));
    }

    // Serialise anonymous object to JSON and inspect field values
    private static bool ContainsEdgeContext(object payload)
    {
        var json = JsonSerializer.Serialize(payload);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        return root.TryGetProperty("nextNode", out var nn) && nn.GetString() == "reviewer" &&
               root.TryGetProperty("edgeCondition", out var ec) && ec.GetString() == "no error" &&
               root.TryGetProperty("edgeStyle", out var es) && es.GetString() == "default";
    }

    [Fact]
    public async Task PushNodeStatusAsync_IncludesAttemptFromPayload()
    {
        // Arrange: node.started payload carries the real retry attempt from RunPublisher.node_started
        var payloadJson = """{"node": "coder", "attempt": 2}""";
        var evt = new FactoryEvent(
            EventTypes.NodeStarted,
            "run-attempt-1",
            JsonDocument.Parse(payloadJson),
            DateTime.UtcNow);

        // Act
        await BuildSut().DispatchForTestAsync(evt);

        // Assert: SignalR payload carries attempt=2 through to the client
        var calls = _clientProxy.ReceivedCalls().ToList();
        Assert.Contains(calls, c =>
            c.GetMethodInfo().Name == "SendCoreAsync" &&
            c.GetArguments()[0] is string method && method == "NodeStatusChanged" &&
            c.GetArguments()[1] is object[] args &&
            args.Length > 0 &&
            ContainsAttempt(args[0], 2));
    }

    [Fact]
    public async Task PushNodeStatusAsync_MissingAttempt_DoesNotFabricateDefault()
    {
        // Arrange: no `attempt` field — the client must keep its last known value
        // rather than being overwritten with a fabricated 1 (the bug fixed in the frontend at 9d5898af).
        var payloadJson = """{"node": "coder"}""";
        var evt = new FactoryEvent(
            EventTypes.NodeStarted,
            "run-attempt-2",
            JsonDocument.Parse(payloadJson),
            DateTime.UtcNow);

        // Act
        await BuildSut().DispatchForTestAsync(evt);

        // Assert: attempt is absent/null, never a fabricated value
        var calls = _clientProxy.ReceivedCalls().ToList();
        Assert.Contains(calls, c =>
            c.GetMethodInfo().Name == "SendCoreAsync" &&
            c.GetArguments()[0] is string method && method == "NodeStatusChanged" &&
            c.GetArguments()[1] is object[] args &&
            args.Length > 0 &&
            ContainsNullAttempt(args[0]));
    }

    private static bool ContainsAttempt(object payload, int expectedAttempt)
    {
        var json = JsonSerializer.Serialize(payload);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        return root.TryGetProperty("attempt", out var a) &&
               a.ValueKind == JsonValueKind.Number &&
               a.GetInt32() == expectedAttempt;
    }

    private static bool ContainsNullAttempt(object payload)
    {
        var json = JsonSerializer.Serialize(payload);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        return root.TryGetProperty("attempt", out var a) && a.ValueKind == JsonValueKind.Null;
    }

    [Fact]
    public async Task PushGateWaitingAsync_BroadcastsToAllClients()
    {
        // Arrange
        _hubClients.All.Returns(_clientProxy);

        var payloadJson = """{"task_id": "task-abc"}""";
        var evt = new FactoryEvent(
            EventTypes.RunGateWaiting,
            "run-999",
            JsonDocument.Parse(payloadJson),
            DateTime.UtcNow);

        // Act
        await BuildSut().DispatchForTestAsync(evt);

        // Assert: GateWaiting broadcast sent to All with correct runId and taskId
        var calls = _clientProxy.ReceivedCalls().ToList();
        Assert.Contains(calls, c =>
            c.GetMethodInfo().Name == "SendCoreAsync" &&
            c.GetArguments()[0] is string method && method == "GateWaiting" &&
            c.GetArguments()[1] is object[] args &&
            args.Length > 0 &&
            ContainsGateWaitingPayload(args[0], "run-999", "task-abc"));
    }

    private static bool ContainsGateWaitingPayload(object payload, string expectedRunId, string expectedTaskId)
    {
        var json = JsonSerializer.Serialize(payload);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        return root.TryGetProperty("runId", out var r) && r.GetString() == expectedRunId &&
               root.TryGetProperty("taskId", out var t) && t.GetString() == expectedTaskId;
    }

    private static bool ContainsEmptyEdgeDefaults(object payload)
    {
        var json = JsonSerializer.Serialize(payload);
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        return root.TryGetProperty("nextNode", out var nn) && nn.GetString() == "" &&
               root.TryGetProperty("edgeCondition", out var ec) && ec.GetString() == "" &&
               root.TryGetProperty("edgeStyle", out var es) && es.GetString() == "";
    }

    private static readonly Guid RunId = Guid.Parse("11111111-1111-1111-1111-111111111111");
    private static readonly Guid TaskId = Guid.Parse("22222222-2222-2222-2222-222222222222");

    private async Task DispatchAsync(string type, string payloadJson)
    {
        _hubClients.All.Returns(_clientProxy);
        await BuildSut().DispatchForTestAsync(
            new FactoryEvent(type, RunId.ToString(), JsonDocument.Parse(payloadJson), DateTime.UtcNow));
    }

    private AttentionItem[] CreatedItems() => _attention.ReceivedCalls()
        .Where(c => c.GetMethodInfo().Name == nameof(IAttentionRepository.CreateAsync))
        .Select(c => (AttentionItem)c.GetArguments()[0]!).ToArray();

    [Fact]
    public async Task GateWaiting_RecordsTheApprovalActionByItsCatalogName()
    {
        await DispatchAsync(EventTypes.RunGateWaiting, $$"""{"task_id":"{{TaskId}}"}""");

        var item = Assert.Single(CreatedItems());
        Assert.Equal("wait_for_approval", item.Node);
        Assert.Equal(TaskId, item.TaskId);
    }

    [Theory]
    [InlineData(true, 1)]
    [InlineData(false, 0)]
    public async Task Activity_IsKeptAsAnAttentionItemOnlyWhenItAsksForOne(bool requiresAttention, int expected)
    {
        await DispatchAsync(EventTypes.ActivityNodeFailed, $$"""
            {"task_id":"{{TaskId}}","node":"coder","message":"broke","event_type":"node_failed",
             "requires_attention":{{(requiresAttention ? "true" : "false")}},"metadata":{"k":1} }
            """);

        var items = CreatedItems();
        Assert.Equal(expected, items.Length);
        Assert.All(items, i => Assert.Equal(("coder", "node_failed", "broke", """{"k":1}"""), (i.Node, i.EventType, i.Message, i.Metadata)));
    }

    [Fact]
    public async Task GateApproved_ResolvesTheWaitingItem()
    {
        await DispatchAsync(EventTypes.ActivityGateApproved, """{"event_type":"gate_approved"}""");
        await _attention.Received().ResolveByRunAndTypeAsync(RunId, "gate_waiting", "system");
    }

    [Fact]
    public async Task QualityPassed_StoresASnapshotFromMetadata()
    {
        await DispatchAsync(EventTypes.ActivityQualityPassed, $$"""
            {"task_id":"{{TaskId}}","event_type":"quality_passed","metadata":{"repo":"o/r","files_analyzed":7} }
            """);
        await _quality.Received().CreateAsync(
            Arg.Is<QualitySnapshot>(q => q.Repo == "o/r" && q.FilesAnalyzed == 7 && q.RunId == RunId), Arg.Any<CancellationToken>());
    }
}
