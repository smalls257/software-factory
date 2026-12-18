using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// F-04: the skip must be storable, or intake would throw on the CHECK and the stranger's event would vanish.
public class TriggerAuthorSkipPersistenceTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private readonly NpgsqlDataSource _db = NpgsqlDataSource.Create(fx.ConnectionString);

    [Fact]
    public async Task SkippedUntrustedAuthor_IsStoredWithItsReason_AndAllowedAuthorsSurvive()
    {
        var projectName = $"trg-{Guid.NewGuid():N}";
        await fx.SeedProjectAsync(projectName);
        await using var conn = _db.CreateConnection();
        var projectId = await Dapper.SqlMapper.ExecuteScalarAsync<Guid>(conn, "SELECT id FROM projects WHERE name = @projectName", new { projectName });
        var spec = new FiringSpec.GitHubIssue("factory", "opened", ["vetted"]);
        var trigger = new Trigger(Guid.NewGuid(), projectId, "on-issue", "l@1", "me/app",
            new Dictionary<string, TriggerBinding>(), spec, TriggerState.Active, TriggerApproval.None,
            TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        Assert.True(await new TriggerRepository(_db).TryInsertAsync(trigger));

        var firings = new TriggerFiringRepository(_db);
        var skipped = new NewFiring(Guid.NewGuid(), trigger.Id, "event:github_issue", "k", new Dictionary<string, string>(),
            FiringOutcome.SkippedUntrustedAuthor, "author 'mallory' is not in the trigger's allowed_authors");
        Assert.Equal(FiringInsert.Inserted, await firings.TryInsertAsync(skipped));

        var row = Assert.Single(await firings.ListForTriggerAsync(trigger.Id, 10));
        Assert.Equal(FiringOutcome.SkippedUntrustedAuthor, row.Outcome);
        Assert.Contains("mallory", row.OutcomeDetail);
        var stored = (FiringSpec.GitHubIssue)(await new TriggerRepository(_db).GetAsync(trigger.Id)).Value.Firing;
        Assert.Equal(["vetted"], stored.AllowedAuthors);
    }
}
