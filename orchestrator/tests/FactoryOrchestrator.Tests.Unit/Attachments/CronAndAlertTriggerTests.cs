using System.Text;
using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Scheduler;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class CronAndAlertTriggerTests
{
    internal static Trigger MakeTrigger(
        FiringSpec firing,
        TriggerState state = TriggerState.Active,
        string repo = "me/app",
        string field = "fired_at") =>
        new(Guid.NewGuid(), Guid.NewGuid(), $"t-{Guid.NewGuid():N}", "loop@1", repo,
            new Dictionary<string, TriggerBinding> { ["val"] = new TriggerBinding.FromEvent(field) },
            firing, state, TriggerApproval.None, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);

    [Fact]
    public void FiringSpec_NewVariants_RoundTripOnDiscriminator()
    {
        FiringSpec[] specs =
        [
            new FiringSpec.Cron("*/15 * * * *", "UTC"),
            new FiringSpec.AlertWebhook("grafana", "critical", "checkout"),
            new FiringSpec.PullRequest("opened", "main", "auto-review"),
            new FiringSpec.WorkflowRun("ci.yml", "failure", "main"),
        ];
        foreach (var spec in specs)
        {
            var json = JsonSerializer.Serialize(spec);
            Assert.Equal(spec, JsonSerializer.Deserialize<FiringSpec>(json));
        }
    }

    [Fact]
    public void NewFiringSpecs_MatchExpectedEventsAndRejectMismatches()
    {
        var alert = new AlertWebhookEvent("grafana", "HighLatency", "critical", "firing", "checkout", "p99 > 2s", "https://g/1");
        Assert.True(new FiringSpec.AlertWebhook("Grafana", "CRITICAL", "checkout").Matches(alert, "observer/none"));
        Assert.False(new FiringSpec.AlertWebhook("datadog", null, null).Matches(alert, "observer/none"));

        var pr = new PullRequestEvent("Me/App", "42", "Fix bug", "desc", "https://gh/42", "opened", "feat/x", "main", "sha1", "dev", "review");
        Assert.True(new FiringSpec.PullRequest("opened", "main", "Review").Matches(pr, "me/app"));
        Assert.False(new FiringSpec.PullRequest("closed", "main", null).Matches(pr, "me/app"));
        Assert.False(new FiringSpec.PullRequest("opened", "main", null).Matches(pr, "other/app"));

        var wf = new WorkflowRunEvent("me/app", "99", "CI", "completed", "completed", "failure", "main", "sha2", "https://gh/runs/99");
        Assert.True(new FiringSpec.WorkflowRun("ci", "failure", "main").Matches(wf, "Me/App"));
        Assert.False(new FiringSpec.WorkflowRun("ci", "success", "main").Matches(wf, "me/app"));
    }

    [Theory]
    [InlineData("*/15 * * * *", "2026-12-12T10:30:00Z", null, true)]
    [InlineData("*/15 * * * *", "2026-12-12T10:31:00Z", null, false)]
    [InlineData("0 9 * * 1-5", "2026-12-14T09:00:00Z", null, true)]
    [InlineData("0 9 * * 1-5", "2026-12-12T09:00:00Z", null, false)]
    [InlineData("0 0 * * 7", "2026-12-13T00:00:00Z", null, true)]
    [InlineData("@hourly", "2026-12-12T14:00:00Z", null, true)]
    [InlineData("30 10 * * *", "2026-12-12T15:30:00Z", "America/New_York", true)]
    public void CronScheduleMatcher_EvaluatesSchedulesAndTimezones(string expr, string isoUtc, string? tz, bool expected)
    {
        var utc = DateTime.Parse(isoUtc).ToUniversalTime();
        Assert.Equal(expected, CronScheduleMatcher.Matches(expr, utc, tz));
    }

    [Theory]
    [InlineData("* * * *")]
    [InlineData("60 * * * *")]
    [InlineData("*/0 * * * *")]
    [InlineData("not-a-cron")]
    public void CronScheduleMatcher_RejectsInvalidExpressions(string expr)
    {
        Assert.False(CronScheduleMatcher.IsValid(expr));
    }

    [Fact]
    public async Task CronTriggerEvaluator_FiresActiveTriggerOncePerUtcMinuteAndSkipsPaused()
    {
        var triggers = new InMemoryTriggerRepository();
        var firings = new InMemoryFiringRepository();
        var runtime = new InMemoryTriggerRuntime(triggers, firings);
        var submitter = new StubRunSubmitter();
        var engine = new TriggerFiringEngine(runtime, submitter, firings, NullLogger<TriggerFiringEngine>.Instance);
        var evaluator = new CronTriggerEvaluator(triggers, firings, engine, NullLogger<CronTriggerEvaluator>.Instance);

        var active = MakeTrigger(new FiringSpec.Cron("*/5 * * * *"), TriggerState.Active, "observer/none");
        var paused = MakeTrigger(new FiringSpec.Cron("*/5 * * * *"), TriggerState.Paused, "observer/none");
        triggers.Rows[active.Id] = active;
        triggers.Rows[paused.Id] = paused;

        var tick1 = new DateTime(2026, 12, 12, 14, 15, 10, DateTimeKind.Utc);
        var tick2 = new DateTime(2026, 12, 12, 14, 15, 40, DateTimeKind.Utc);

        Assert.Equal(1, await evaluator.EvaluateDueAsync(tick1));
        Assert.Equal(0, await evaluator.EvaluateDueAsync(tick2));

        var firing = Assert.Single(firings.Rows.Values);
        Assert.Equal(active.Id, firing.TriggerId);
        Assert.Equal($"cron:{active.Id:D}:202612121415", firing.DedupeKey);
        Assert.Equal(FiringOutcome.Started, firing.Outcome);
    }

    [Fact]
    public async Task CronTriggerHostedService_RunTickAsyncInvokesScopedEvaluator()
    {
        var evaluator = Substitute.For<ICronTriggerEvaluator>();
        evaluator.EvaluateDueAsync(Arg.Any<DateTime>(), Arg.Any<CancellationToken>()).Returns(2);
        var services = new ServiceCollection();
        services.AddScoped(_ => evaluator);
        await using var provider = services.BuildServiceProvider();
        var svc = new CronTriggerHostedService(
            provider.GetRequiredService<IServiceScopeFactory>(),
            NullLogger<CronTriggerHostedService>.Instance);

        var fired = await svc.RunTickAsync(DateTime.UtcNow, CancellationToken.None);

        Assert.Equal(2, fired);
        await evaluator.Received(1).EvaluateDueAsync(Arg.Any<DateTime>(), Arg.Any<CancellationToken>());
    }

    [Theory]
    [InlineData("{\"status\":\"firing\",\"commonLabels\":{\"alertname\":\"HighCPU\",\"severity\":\"critical\",\"service\":\"api\"},\"commonAnnotations\":{\"summary\":\"CPU 95%\"},\"groupKey\":\"gk1\"}", "grafana", "HighCPU", "critical", "api")]
    [InlineData("{\"id\":\"dd-1\",\"title\":\"DiskFull\",\"alert_type\":\"error\",\"alert_transition\":\"Triggered\",\"service\":\"worker\",\"body\":\"99%\",\"link\":\"https://dd/1\"}", "datadog", "DiskFull", "error", "worker")]
    [InlineData("{\"event\":{\"id\":\"pd-1\",\"event_type\":\"incident.triggered\",\"data\":{\"title\":\"DBDown\",\"urgency\":\"high\",\"status\":\"triggered\",\"html_url\":\"https://pd/1\",\"service\":{\"summary\":\"postgres\"}}}}", "pagerduty", "DBDown", "high", "postgres")]
    [InlineData("{\"Type\":\"Notification\",\"MessageId\":\"sns-1\",\"TopicArn\":\"arn:aws:sns:us-east-1:1:alerts\",\"Message\":\"{\\\"AlarmName\\\":\\\"ErrorRateHigh\\\",\\\"NewStateValue\\\":\\\"ALARM\\\",\\\"NewStateReason\\\":\\\"Threshold crossed\\\",\\\"Trigger\\\":{\\\"Namespace\\\":\\\"AWS/ECS\\\"}}\"}", "cloudwatch", "ErrorRateHigh", "critical", "AWS/ECS")]
    [InlineData("{\"source\":\"prometheus\",\"alert_name\":\"PodCrashLoop\",\"severity\":\"warning\",\"status\":\"firing\",\"service\":\"billing\",\"summary\":\"restarting\",\"url\":\"https://prom/1\",\"id\":\"p1\"}", "prometheus", "PodCrashLoop", "warning", "billing")]
    public void AlertWebhooksController_NormalizesSupportedAlertProviders(
        string json, string expectedSource, string expectedName, string expectedSeverity, string expectedService)
    {
        using var doc = JsonDocument.Parse(json);
        var (evt, dedupeKey) = AlertWebhooksController.ParseAlert(doc.RootElement);

        Assert.Equal(expectedSource, evt.Source);
        Assert.Equal(expectedName, evt.AlertName);
        Assert.Equal(expectedSeverity, evt.Severity);
        Assert.Equal(expectedService, evt.Service);
        Assert.False(string.IsNullOrWhiteSpace(dedupeKey));
    }

    [Fact]
    public async Task AlertWebhooksController_ValidatesWebhookTokenAndForwardsIntoIntake()
    {
        var triggers = new InMemoryTriggerRepository();
        var firings = new InMemoryFiringRepository();
        var receipts = new InMemoryReceipts();
        var runtime = new InMemoryTriggerRuntime(triggers, firings);
        var submitter = new StubRunSubmitter();
        var engine = new TriggerFiringEngine(runtime, submitter, firings, NullLogger<TriggerFiringEngine>.Instance);
        var intake = new TriggerEventIntake(triggers, firings, receipts, engine, NullLogger<TriggerEventIntake>.Instance);

        var trigger = MakeTrigger(new FiringSpec.AlertWebhook("grafana", "critical", null), repo: "observer/none", field: "alert_name");
        triggers.Rows[trigger.Id] = trigger;

        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?> { ["Factory:WebhookSecret"] = "top-secret" })
            .Build();
        var controller = new AlertWebhooksController(intake, config, NullLogger<AlertWebhooksController>.Instance);

        const string body = "{\"status\":\"firing\",\"commonLabels\":{\"alertname\":\"OOM\",\"severity\":\"critical\"},\"groupKey\":\"gk-oom\"}";
        controller.ControllerContext = new ControllerContext { HttpContext = BuildHttpContext(body, token: "wrong") };
        Assert.IsType<UnauthorizedObjectResult>(await controller.ReceiveAlert(CancellationToken.None));

        controller.ControllerContext = new ControllerContext { HttpContext = BuildHttpContext(body, token: "top-secret") };
        var ok = Assert.IsType<OkObjectResult>(await controller.ReceiveAlert(CancellationToken.None));
        var report = Assert.IsType<IntakeReport>(ok.Value);
        Assert.Equal(1, report.Started);
        Assert.Single(firings.Rows);
    }

    [Fact]
    public async Task TriggerDraftValidator_AllowsObserverRepoForObserverTriggersAndRejectsInvalidCron()
    {
        var projects = new InMemoryProjects();
        var registry = new StubLoopRegistry(new LoopVersionInfo("obs", 1, []));
        var validator = new TriggerDraftValidator(projects, registry);

        var cronDraft = new TriggerDraft("nightly", "obs@1", "observer/none",
            new Dictionary<string, TriggerBinding>(), new FiringSpec.Cron("0 2 * * *"),
            TriggerApproval.None, TriggerConcurrency.Serialize);
        Assert.True((await validator.ValidateAsync(projects.Project.Id, cronDraft, CancellationToken.None)).IsSuccess);

        var emptyRepoAlert = cronDraft with { Repo = "", Firing = new FiringSpec.AlertWebhook("grafana") };
        Assert.True((await validator.ValidateAsync(projects.Project.Id, emptyRepoAlert, CancellationToken.None)).IsSuccess);

        var badCron = cronDraft with { Firing = new FiringSpec.Cron("bad cron") };
        var badCronResult = await validator.ValidateAsync(projects.Project.Id, badCron, CancellationToken.None);
        Assert.Equal(TriggerError.BindingInvalid, badCronResult.Error.Code);

        var repoBoundWithObserverRepo = cronDraft with { Firing = new FiringSpec.PullRequest("opened") };
        var repoResult = await validator.ValidateAsync(projects.Project.Id, repoBoundWithObserverRepo, CancellationToken.None);
        Assert.Equal(TriggerError.RepoNotRegistered, repoResult.Error.Code);
    }

    private static DefaultHttpContext BuildHttpContext(string body, string? token = null, string? ghEvent = null)
    {
        var ctx = new DefaultHttpContext();
        ctx.Request.Body = new MemoryStream(Encoding.UTF8.GetBytes(body));
        if (token is not null) ctx.Request.Headers["X-Factory-Webhook-Token"] = token;
        if (ghEvent is not null) ctx.Request.Headers["X-GitHub-Event"] = ghEvent;
        return ctx;
    }
}
