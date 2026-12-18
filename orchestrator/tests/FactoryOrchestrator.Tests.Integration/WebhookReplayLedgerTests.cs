using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class WebhookReplayLedgerTests : IClassFixture<PostgresFixture>
{
    private readonly PostgresFixture _fx;

    public WebhookReplayLedgerTests(PostgresFixture fx) => _fx = fx;

    [Fact]
    public async Task OnlyTheFirstOfManyParallelClaimsWins()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var ledger = new WebhookReplayLedger(dataSource);
        var key = $"body-sha256:{Guid.NewGuid():N}";

        var claims = await Task.WhenAll(Enumerable.Range(0, 8).Select(_ => ledger.TryClaimAsync(key, CancellationToken.None)));

        Assert.Equal(1, claims.Count(won => won));
    }

    [Fact]
    public async Task AReleasedClaimCanBeTakenAgain()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var ledger = new WebhookReplayLedger(dataSource);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        Assert.True(await ledger.TryClaimAsync(key, CancellationToken.None));
        Assert.False(await ledger.TryClaimAsync(key, CancellationToken.None));

        await ledger.ReleaseAsync(key, CancellationToken.None);

        Assert.True(await ledger.TryClaimAsync(key, CancellationToken.None));
    }

    [Fact]
    public async Task PruningTheDeliveryLogDoesNotForgetAKey()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var ledger = new WebhookReplayLedger(dataSource);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        await ledger.TryClaimAsync(key, CancellationToken.None);

        await using var conn = dataSource.CreateConnection();
        await using var prune = new NpgsqlCommand("DELETE FROM webhook_events", conn);
        await conn.OpenAsync();
        await prune.ExecuteNonQueryAsync();

        Assert.False(await ledger.TryClaimAsync(key, CancellationToken.None));
    }

    [Fact]
    public async Task AKeyOlderThanTheRetentionCanBeClaimedAgain()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        await new WebhookReplayLedger(dataSource).TryClaimAsync(key, CancellationToken.None);

        var shortRetention = new WebhookReplayLedger(dataSource, TimeSpan.FromMilliseconds(-1));

        Assert.True(await shortRetention.TryClaimAsync(key, CancellationToken.None));
    }

    [Fact]
    public async Task AClaimWhoseHandlerNeverReportedBackIsReclaimableOnceItsLeaseRunsOut()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        await new WebhookReplayLedger(dataSource).TryClaimAsync(key, CancellationToken.None);

        var expiredLease = new WebhookReplayLedger(dataSource, lease: TimeSpan.FromMilliseconds(-1));

        Assert.True(await expiredLease.TryClaimAsync(key, CancellationToken.None));
    }

    [Fact]
    public async Task AClaimInsideItsLeaseIsNotReclaimable()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var ledger = new WebhookReplayLedger(dataSource);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        await ledger.TryClaimAsync(key, CancellationToken.None);

        Assert.False(await ledger.TryClaimAsync(key, CancellationToken.None));
    }

    [Fact]
    public async Task AHandledKeyStaysClaimedEvenAfterItsLeaseRunsOut()
    {
        await using var dataSource = NpgsqlDataSource.Create(_fx.ConnectionString);
        var key = $"body-sha256:{Guid.NewGuid():N}";
        var ledger = new WebhookReplayLedger(dataSource);
        await ledger.TryClaimAsync(key, CancellationToken.None);
        await ledger.MarkHandledAsync(key, CancellationToken.None);

        var expiredLease = new WebhookReplayLedger(dataSource, lease: TimeSpan.FromMilliseconds(-1));

        Assert.False(await expiredLease.TryClaimAsync(key, CancellationToken.None));
    }
}
