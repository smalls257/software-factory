using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public static class PersistenceServiceCollectionExtensions
{
    /// <summary>
    /// Registers the shared Postgres data source every host's Dapper repositories resolve.
    /// Configuring Dapper here — rather than leaving each host to call DapperSetup.Configure()
    /// on its own — means a host cannot register a working data source without also getting
    /// snake_case column mapping and the custom type handlers. A process that skips it doesn't
    /// error; it just silently drops every snake_case column (repo_url, project_id, ...) to its
    /// CLR default, so this has to be structural, not a step a new entrypoint has to remember.
    /// </summary>
    public static IServiceCollection AddFactoryDataSource(this IServiceCollection services, string connectionString)
    {
        DapperSetup.Configure();
        return services.AddSingleton(NpgsqlDataSource.Create(connectionString));
    }
}
