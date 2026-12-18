using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;
using Testcontainers.PostgreSql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Lightweight Postgres fixture for repository-level integration tests — container +
/// migrations, no web app. Prefer this over <see cref="OrchestratorFixture"/> when a
/// test only needs a migrated database and not the full API surface.
/// </summary>
public sealed class PostgresFixture : IAsyncLifetime
{
    private readonly PostgreSqlContainer _postgres = new PostgreSqlBuilder()
        .WithDatabase("factory_orchestrator")
        .WithUsername("postgres")
        .WithPassword("postgres")
        .Build();

    public string ConnectionString => _postgres.GetConnectionString();

    // Lazy so the data source is created after the container starts and the
    // connection string is available. Tests access this after InitializeAsync.
    private NpgsqlDataSource? _dataSource;
    public NpgsqlDataSource DataSource => _dataSource
        ?? throw new InvalidOperationException("DataSource is not available until InitializeAsync completes.");

    public async Task InitializeAsync()
    {
        await _postgres.StartAsync();
        _dataSource = NpgsqlDataSource.Create(ConnectionString);
        await Migrations.ApplyAsync(ConnectionString);
        await ApplySharedTablesSchemaAsync();
    }

    // Context-service OWNS these five tables; integration tests run without
    // context-service, so the fixture materializes them here instead of the
    // (now tombstoned) production orchestrator migrations 35/36/37.
    private async Task ApplySharedTablesSchemaAsync()
    {
        var sharedTablesSql = await File.ReadAllTextAsync(
            Path.Combine(AppContext.BaseDirectory, "Fixtures", "SharedTablesSchema.sql"));
        await using var conn = new NpgsqlConnection(ConnectionString);
        await conn.OpenAsync();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = sharedTablesSql;
        await cmd.ExecuteNonQueryAsync();
    }

    public Task DisposeAsync() => _postgres.DisposeAsync().AsTask();

    /// <summary>
    /// Boots a WebApplicationFactory against the test container with stubbed Pin and
    /// GitHub App credential services.
    /// The factory is IAsyncDisposable — use <c>await using</c> in each test.
    /// </summary>
    public WebApplicationFactory<Program> StartApi(Action<IServiceCollection>? extra = null)
    {
        return new WebApplicationFactory<Program>()
            .WithWebHostBuilder(builder =>
            {
                builder.ApplyCoreSettings(ConnectionString)
                       .ApplyPlaceholders();

                builder.ConfigureTestServices(services =>
                {
                    ReplacePinServices(services, ["sf-acceptance@4"]);
                    ReplaceGitHubAppCredentials(services);
                    extra?.Invoke(services);
                });
            });
    }

    /// <summary>
    /// Returns an HttpClient against the given test factory pre-loaded with the
    /// test API key. /api/runs is auth-gated; tests must use this helper.
    /// </summary>
    public static HttpClient CreateAuthenticatedClient(WebApplicationFactory<Program> factory)
    {
        var client = factory.CreateClient();
        client.DefaultRequestHeaders.Add("X-Api-Key", TestHostDefaults.ApiKey);
        return client;
    }

    /// <summary>Insert a project row for tests that need an existing project.</summary>
    public async Task SeedProjectAsync(string name)
    {
        await using var conn = new NpgsqlConnection(ConnectionString);
        await conn.OpenAsync();
        await using var cmd = conn.CreateCommand();
        // projects.name has no UNIQUE constraint, so duplicate inserts would yield
        // two rows and break QuerySingleOrDefault. Skip if a row with this name exists.
        cmd.CommandText = """
            INSERT INTO projects (id, name, status, created_at, updated_at)
            SELECT @id, @name, 'Active', now(), now()
            WHERE NOT EXISTS (SELECT 1 FROM projects WHERE name = @name)
            """;
        cmd.Parameters.AddWithValue("id", Guid.NewGuid());
        cmd.Parameters.AddWithValue("name", name);
        await cmd.ExecuteNonQueryAsync();
    }

    private static void ReplacePinServices(IServiceCollection services, IEnumerable<string> allowedLoops)
    {
        var resolver = services.SingleOrDefault(d => d.ServiceType == typeof(IPinResolver));
        if (resolver is not null) services.Remove(resolver);
        services.AddSingleton<IPinResolver>(new StubPinResolver(allowedLoops));

        var source = services.SingleOrDefault(d => d.ServiceType == typeof(IPinSource));
        if (source is not null) services.Remove(source);
        services.AddSingleton<IPinSource, StubPinSource>();
    }

    // AgentContainerStalenessSweeper (a hosted service, started unconditionally) resolves
    // IGitHubAppCredentialSource transitively via ITerminalSessionFactory at host startup.
    // The real source reads env vars directly, which aren't set in test environments.
    private static void ReplaceGitHubAppCredentials(IServiceCollection services)
    {
        var existing = services.SingleOrDefault(d => d.ServiceType == typeof(IGitHubAppCredentialSource));
        if (existing is not null) services.Remove(existing);
        services.AddSingleton<IGitHubAppCredentialSource, FakeGitHubAppCredentialSource>();
    }
}
