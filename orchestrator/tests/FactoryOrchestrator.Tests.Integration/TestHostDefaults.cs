using Microsoft.AspNetCore.Hosting;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Centralized host-builder defaults shared by every integration fixture.
/// Each fixture only needs to call these helpers and then layer in its own
/// deviations (Monitor timeout, custom Scheduler interval).
/// </summary>
public static class TestHostDefaults
{
    public const string ApiKey = "test-api-key-12345";

    /// <summary>
    /// Test API key + Postgres connection + empty Redis (selects InMemoryEventBus).
    /// </summary>
    public static IWebHostBuilder ApplyCoreSettings(this IWebHostBuilder builder, string connectionString)
    {
        builder.UseSetting("OrchestratorApiKey", ApiKey);
        builder.UseSetting("ConnectionStrings:Factory", connectionString);
        builder.UseSetting("ConnectionStrings:Redis", "");
        builder.UseSetting("GitHub:WebhookSecret", SignedWebhooks.GitHubSecret);
        builder.UseSetting("Jira:WebhookSecret", SignedWebhooks.JiraSecret);
        builder.UseSetting("Factory:WebhookSecret", SignedWebhooks.AlertSecret);
        SignedWebhooks.PinSecretsInProcess();
        return builder;
    }

    /// <summary>
    /// Override every <c>__SET_*__</c> placeholder that appsettings.Development.json
    /// ships with so the startup guard in Program.cs doesn't refuse to boot. The
    /// integration test host never actually invokes Python, so /tmp paths are fine.
    /// </summary>
    public static IWebHostBuilder ApplyPlaceholders(this IWebHostBuilder builder)
    {
        builder.UseSetting("ConversationAgent:WorkingDirectory", "/tmp");
        builder.UseSetting("ConversationAgent:PythonExecutable", "python3");
        builder.UseSetting("ConversationAgent:RecipesDirectory", "/tmp/recipes");
        // Disable the real Jira wiring — FakeJiraClient is substituted in fixtures, so
        // the token guard in Program.cs must not run. BaseUrl is still set so the
        // JiraIssuesController 503-guard has a non-empty value to inspect.
        builder.UseSetting("Jira:Enabled", "false");
        builder.UseSetting("Jira:BaseUrl", "https://test.atlassian.net");
        builder.UseSetting("Jira:Email", "jira-test@example.com");
        // The test host has no context-service to gate on and materializes the
        // context-service-owned tables via PostgresFixture, so the boot-ordering
        // migrations gate must not run — same rationale as Jira:Enabled above.
        builder.UseSetting("ContextService:GateMigrations", "false");
        return builder;
    }
}
