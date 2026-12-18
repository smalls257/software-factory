using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Tests.Unit.Api;

public class AttentionControllerTests
{
    private sealed class RecordingAttention : IAttentionRepository
    {
        public List<AttentionItem> Created { get; } = [];
        public Task<AttentionItem> CreateAsync(AttentionItem item, CancellationToken ct = default)
        { Created.Add(item); return Task.FromResult(item); }
        public Task<IReadOnlyList<AttentionItem>> ListAsync(bool? resolved = null, string? eventType = null,
            Guid? taskId = null, int limit = 50, CancellationToken ct = default) =>
            Task.FromResult<IReadOnlyList<AttentionItem>>([]);
        public Task ResolveAsync(Guid id, string? resolvedBy = null, CancellationToken ct = default) => Task.CompletedTask;
        public Task ResolveByRunAndTypeAsync(Guid runId, string eventType, string? resolvedBy = null, CancellationToken ct = default) => Task.CompletedTask;
        public Task<int> UnresolvedCountAsync(CancellationToken ct = default) => Task.FromResult(0);
    }

    private static CreateAttentionRequest Request(string? runId, string? taskId = null) =>
        new(runId, taskId ?? Guid.NewGuid().ToString(), "ask_for_help", null, "need help");

    [Theory]
    [InlineData(null)]
    [InlineData("00000000-0000-0000-0000-000000000000")]
    public async Task Create_RejectsAMissingOrAllZeroRunId_AndStoresNothing(string? runId)
    {
        var repo = new RecordingAttention();
        var result = await new AttentionController(repo).Create(Request(runId));
        Assert.IsType<BadRequestObjectResult>(result);
        Assert.Empty(repo.Created);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("not-a-guid")]
    [InlineData("00000000-0000-0000-0000-000000000000")]
    public async Task Create_RejectsAMissingOrAllZeroTaskId_AndStoresNothing(string? taskId)
    {
        var repo = new RecordingAttention();
        var request = new CreateAttentionRequest(Guid.NewGuid().ToString(), taskId, "n", null, "m");
        var result = await new AttentionController(repo).Create(request);
        Assert.IsType<BadRequestObjectResult>(result);
        Assert.Empty(repo.Created);
    }

    [Fact]
    public async Task Create_StoresTheItemUnderTheRunIdTheWorkerSent()
    {
        var repo = new RecordingAttention();
        var runId = Guid.NewGuid();
        var result = await new AttentionController(repo).Create(Request(runId.ToString()));
        Assert.IsType<CreatedResult>(result);
        Assert.Equal(runId, Assert.Single(repo.Created).RunId);
    }
}
