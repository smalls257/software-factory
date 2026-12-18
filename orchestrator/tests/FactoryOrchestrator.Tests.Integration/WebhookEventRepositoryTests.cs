using System.Text.Json;
using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class WebhookEventRepositoryTests : IClassFixture<PostgresFixture>
{
    private readonly PostgresFixture _fx;

    public WebhookEventRepositoryTests(PostgresFixture fx) => _fx = fx;

    [Fact]
    public async Task RecordAsync_InsertsRow_AndListByPrReturnsIt()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var repo = new WebhookEventRepository(dataSource);

        // Use a unique repo slug so parallel test runs don't bleed into each other.
        var repoSlug = $"owner/pr-insert-{Guid.NewGuid():N}";
        var payload = JsonDocument.Parse("""{"action":"opened","number":42}""");
        var id = await repo.RecordAsync(
            deliveryId: Guid.NewGuid().ToString(),
            eventType: "pull_request",
            action: "opened",
            repo: repoSlug,
            prNumber: 42,
            payload: payload,
            ct: CancellationToken.None);

        Assert.NotEqual(Guid.Empty, id);

        var events = await repo.ListByPrAsync(repoSlug, 42, CancellationToken.None);
        Assert.Single(events);
        Assert.Equal(id, events[0].Id);
        Assert.Equal("pull_request", events[0].EventType);
        Assert.Equal("opened", events[0].Action);
    }

    [Fact]
    public async Task RecordAsync_DuplicateDeliveryId_ReturnsExistingId()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var repo = new WebhookEventRepository(dataSource);

        var deliveryId = Guid.NewGuid().ToString();
        var payload = JsonDocument.Parse("""{"a":1}""");

        var first = await repo.RecordAsync(
            deliveryId, "push", null, "owner/repo", null, payload, CancellationToken.None);
        var second = await repo.RecordAsync(
            deliveryId, "push", null, "owner/repo", null, payload, CancellationToken.None);

        Assert.Equal(first, second);
    }

    [Fact]
    public async Task UpdateResultAsync_SetsHandledAndResult()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var repo = new WebhookEventRepository(dataSource);

        // Unique repo slug keeps this test's rows isolated from other runs.
        var repoSlug = $"owner/pr-update-{Guid.NewGuid():N}";
        var id = await repo.RecordAsync(
            Guid.NewGuid().ToString(), "pull_request", "opened",
            repoSlug, 7, JsonDocument.Parse("{}"), CancellationToken.None);

        await repo.UpdateResultAsync(id, handled: true, result: "ok", CancellationToken.None);

        var events = await repo.ListByPrAsync(repoSlug, 7, CancellationToken.None);
        Assert.Single(events);
        Assert.True(events[0].Handled);
        Assert.Equal("ok", events[0].HandlerResult);
    }
}
