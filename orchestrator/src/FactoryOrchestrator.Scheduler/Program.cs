using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Composition;
using FactoryOrchestrator.Infrastructure.Events;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Infrastructure.Security;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;
using Npgsql;
using StackExchange.Redis;

namespace FactoryOrchestrator.Scheduler;

// Explicit entry point (not top-level statements) so the generated Program type is
// FactoryOrchestrator.Scheduler.Program and does NOT collide with the API host's
// global Program type when both assemblies are referenced by the test projects.
internal static class Program
{
    private static void Main(string[] args)
    {
        var builder = Host.CreateApplicationBuilder(args);

        var connectionString = builder.Configuration.GetConnectionString("Factory")
            ?? throw new InvalidOperationException("ConnectionStrings:Factory is required");

        builder.Services.Configure<SchedulerOptions>(builder.Configuration.GetSection("Scheduler"));

        // AddFactoryDataSource configures Dapper's snake_case column mapping and type handlers
        // as part of registering the data source — the scheduler is a separate process from the
        // API host, so it cannot rely on the API's own DapperSetup.Configure() call having run.
        builder.Services.AddFactoryDataSource(connectionString);

        // Task queue + query — same TaskRepository/TaskQueue wiring as the API host.
        builder.Services.AddSingleton<TaskRepository>(sp =>
            new TaskRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddSingleton<ITaskRepository>(sp => sp.GetRequiredService<TaskRepository>());
        builder.Services.AddSingleton<ITaskQueueQuery>(sp => sp.GetRequiredService<TaskRepository>());
        builder.Services.AddSingleton<ITaskLookup>(sp => sp.GetRequiredService<TaskRepository>());
        builder.Services.AddSingleton<ITaskClaim>(sp => sp.GetRequiredService<TaskRepository>());
        builder.Services.AddSingleton<IProjectRepository>(sp => new ProjectRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddSingleton<ITriggerRepository>(sp => new TriggerRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddSingleton<ITriggerFiringRepository>(sp => new TriggerFiringRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddSingleton<ITriggerRuntime, PostgresTriggerRuntime>();
        builder.Services.AddSingleton<ITaskQueue>(sp => new TaskQueue(
            sp.GetRequiredService<NpgsqlDataSource>(),
            sp.GetRequiredService<IOptions<SchedulerOptions>>(),
            sp.GetRequiredService<ILogger<TaskQueue>>()));

        // Task runner — claims tasks and queues cycles directly in Postgres.
        var contextServiceUrl = builder.Configuration["ContextServiceUrl"] ?? "http://localhost:8090";
        builder.Services.AddMemoryCache();
        builder.Services.AddTransient<ContextServiceApiKeyHandler>();
        builder.Services.AddHttpClient<IPinClient, HttpPinClient>(client =>
        {
            client.BaseAddress = new Uri(contextServiceUrl);
            client.Timeout = TimeSpan.FromSeconds(10);
        })
        .AddHttpMessageHandler<ContextServiceApiKeyHandler>();
        builder.Services.AddSingleton<IRunControl, PostgresRunControl>();
        builder.Services.AddTransient<IPinResolver, PinResolver>();
        builder.Services.AddSingleton<IFactorySettingsRepository>(sp => new FactorySettingsRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddSingleton<IRunPlacementResolver, RunPlacementResolver>();
        builder.Services.AddSingleton<ITaskRunStarter, TaskRunStarter>();
        builder.Services.AddSingleton<ITaskRunLookup>(sp => new RunRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddScoped<SubmitRunHandler>();
        builder.Services.AddScoped<ISubmissionResolver, SubmissionResolver>();
        builder.Services.AddScoped<ILoopBindingResolver, LoopBindingResolver>();
        builder.Services.AddHttpClient<ILoopRegistryClient, HttpLoopRegistryClient>(client =>
        {
            client.BaseAddress = new Uri(contextServiceUrl);
            client.Timeout = TimeSpan.FromSeconds(10);
        })
        .AddHttpMessageHandler<ContextServiceApiKeyHandler>();
        builder.Services.AddScoped<ISubmittedRunTasks, SubmittedRunTasks>();
        builder.Services.AddScoped<ITriggeredRunSubmitter, TriggeredRunSubmitter>();
        builder.Services.AddScoped<TriggerFiringEngine>();
        builder.Services.AddScoped<IFiringEngine>(sp => sp.GetRequiredService<TriggerFiringEngine>());
        builder.Services.AddScoped<IFiringStarts>(sp => sp.GetRequiredService<TriggerFiringEngine>());
        builder.Services.AddScoped<ICronTriggerEvaluator, CronTriggerEvaluator>();

        builder.Services.AddHostedService<SchedulerService>();
        builder.Services.AddHostedService<CronTriggerHostedService>();

        AddEventConsumer(builder);

        var host = builder.Build();
        host.Run();
    }

    // The Redis event-consumer (Streams.RunEvents -> Postgres) plus the ProjectHub push it
    // performs. Runs here so API/chat/IDE restarts never drop in-flight run events. The
    // ProjectHub push reaches browsers connected to the API host via the SignalR Redis
    // backplane (behaviour-preserving; both hosts share the same backplane).
    private static void AddEventConsumer(HostApplicationBuilder builder)
    {
        var redisConnectionString = builder.Configuration.GetConnectionString("Redis")
            ?? throw new InvalidOperationException(
                "ConnectionStrings:Redis is required for the event-consumer");

        builder.Services.AddSingleton<IConnectionMultiplexer>(
            _ => ConnectionMultiplexer.Connect(redisConnectionString));
        builder.Services.AddSingleton<IEventBus, RedisStreamsEventBus>();

        builder.Services.AddSingleton<IRunRepository>(sp =>
            new RunRepository(sp.GetRequiredService<NpgsqlDataSource>()));
        builder.Services.AddSingleton<IActivityLogger>(sp =>
            new ActivityLogger(sp.GetRequiredService<NpgsqlDataSource>()));

        // SignalR with the Redis backplane — the scheduler's ProjectHub push is relayed to
        // browsers connected to the API host. No MapHub here: this host only publishes.
        builder.Services.AddSignalR().AddStackExchangeRedis(redisConnectionString);

        builder.Services.AddHostedService<EventProcessorService>();
    }
}
