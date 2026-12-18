using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Scheduler;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

/// <summary>
/// The GitHub webhook endpoint feeds workflow_run and pull_request deliveries into trigger intake. Kept apart
/// from CronAndAlertTriggerTests so that file does not grow for the signed-delivery plumbing.
/// </summary>
public class WebhooksTriggerIntakeWiringTests
{
    [Fact]
    public async Task WebhooksController_WiresWorkflowRunAndPullRequestIntoTriggerIntake()
    {
        var triggers = new InMemoryTriggerRepository();
        var firings = new InMemoryFiringRepository();
        var receipts = new InMemoryReceipts();
        var runtime = new InMemoryTriggerRuntime(triggers, firings);
        var submitter = new StubRunSubmitter();
        var engine = new TriggerFiringEngine(runtime, submitter, firings, NullLogger<TriggerFiringEngine>.Instance);
        var intake = new TriggerEventIntake(triggers, firings, receipts, engine, NullLogger<TriggerEventIntake>.Instance);

        var wfTrigger = CronAndAlertTriggerTests.MakeTrigger(new FiringSpec.WorkflowRun("CI", "failure", "main"), repo: "me/app", field: "run_id");
        var prTrigger = CronAndAlertTriggerTests.MakeTrigger(new FiringSpec.PullRequest("synchronize", "main", null), repo: "me/app", field: "pr_number");
        triggers.Rows[wfTrigger.Id] = wfTrigger;
        triggers.Rows[prTrigger.Id] = prTrigger;

        var controller = new WebhooksController(
            Substitute.For<IGitHubPrService>(),
            Substitute.For<Mediator.IMediator>(),
            new ConfigurationBuilder().AddInMemoryCollection(
                new Dictionary<string, string?> { ["GitHub:WebhookSecret"] = "test-github-secret" }).Build(),
            Substitute.For<IWebhookEventRepository>(),
            FirstDeliveryLedger(),
            intake,
            NullLogger<WebhooksController>.Instance);

        const string wfJson = "{\"action\":\"completed\",\"repository\":{\"full_name\":\"me/app\"},\"workflow_run\":{\"id\":555,\"name\":\"CI\",\"status\":\"completed\",\"conclusion\":\"failure\",\"head_branch\":\"main\",\"head_sha\":\"abc\",\"html_url\":\"https://gh/555\"}}";
        controller.ControllerContext = new ControllerContext { HttpContext = SignedHttpContext(wfJson, ghEvent: "workflow_run", signedWith: "test-github-secret") };
        Assert.IsType<OkResult>(await controller.GitHubWebhook(CancellationToken.None));

        const string prJson = "{\"action\":\"synchronize\",\"repository\":{\"full_name\":\"me/app\"},\"pull_request\":{\"number\":12,\"title\":\"T\",\"body\":\"B\",\"html_url\":\"https://gh/12\",\"head\":{\"ref\":\"feat\",\"sha\":\"sha12\"},\"base\":{\"ref\":\"main\"},\"user\":{\"login\":\"dev\"},\"author_association\":\"MEMBER\"}}";
        controller.ControllerContext = new ControllerContext { HttpContext = SignedHttpContext(prJson, ghEvent: "pull_request", signedWith: "test-github-secret") };
        Assert.IsType<OkResult>(await controller.GitHubWebhook(CancellationToken.None));

        Assert.Equal(2, firings.Rows.Count);
        Assert.All(firings.Rows.Values, f => Assert.Equal(FiringOutcome.Started, f.Outcome));
    }

    private static DefaultHttpContext SignedHttpContext(string body, string ghEvent, string signedWith)
    {
        var ctx = new DefaultHttpContext();
        ctx.Request.Body = new MemoryStream(Encoding.UTF8.GetBytes(body));
        ctx.Request.Headers["X-GitHub-Event"] = ghEvent;
        var mac = HMACSHA256.HashData(Encoding.UTF8.GetBytes(signedWith), Encoding.UTF8.GetBytes(body));
        ctx.Request.Headers["X-Hub-Signature-256"] = "sha256=" + Convert.ToHexString(mac).ToLowerInvariant();
        return ctx;
    }

    private static IWebhookReplayLedger FirstDeliveryLedger()
    {
        var ledger = Substitute.For<IWebhookReplayLedger>();
        ledger.TryClaimAsync(default!, default).ReturnsForAnyArgs(true);
        return ledger;
    }
}
