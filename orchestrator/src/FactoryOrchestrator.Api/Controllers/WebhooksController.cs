using System.Text.Json;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Mediator;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[AllowAnonymous]
public class WebhooksController(
    IGitHubPrService gitHubPr,
    IMediator mediator,
    IConfiguration configuration,
    IWebhookEventRepository webhookEvents,
    IWebhookReplayLedger replayLedger,
    TriggerEventIntake triggerIntake,
    ILogger<WebhooksController> logger) : ControllerBase
{
    [HttpPost("webhooks/jira")]
    public async Task<IActionResult> JiraWebhook(CancellationToken ct)
    {
        var rawBody = await WebhookAuthAndAudit.ReadRawBodyAsync(Request, ct);
        var jiraSecret = Environment.GetEnvironmentVariable("JIRA_WEBHOOK_SECRET") ?? configuration["Jira:WebhookSecret"];
        var auth = WebhookAuthAndAudit.CheckSignature(rawBody, jiraSecret, Request.Headers["X-Hub-Signature-256"].FirstOrDefault());
        if (WebhookAuthAndAudit.RefuseUnlessValid(auth, logger, "Jira") is { } refusal) return refusal;

        JsonDocument doc;
        try { doc = JsonDocument.Parse(rawBody); }
        catch { return BadRequest("Invalid JSON payload"); }

        using (doc) return await HandleJiraEventAsync(doc.RootElement, ct);
    }

    private async Task<IActionResult> HandleJiraEventAsync(JsonElement root, CancellationToken ct)
    {
        var webhookEvent = WebhookPayloads.GetStringProp(root, "webhookEvent");
        if (webhookEvent is not ("jira:issue_created" or "jira:issue_updated"))
            return Ok();

        var f = WebhookPayloads.ParseJiraIssueFields(root);
        if (string.IsNullOrEmpty(f.IssueKey)) return BadRequest("Missing issue.key");

        if (webhookEvent == "jira:issue_updated")
            await AcceptJiraTransitionAsync(root, ct);

        var result = await mediator.Send(new HandleJiraWebhookCommand(
            f.IssueKey, f.Summary, f.Description, f.Status, f.IssueType,
            webhookEvent.Replace("jira:", string.Empty), Repo: "", JiraProjectKey: f.JiraProjectKey), ct);
        logger.LogInformation("Jira event {Event} for {Key}: created={Created} statusUpdated={StatusUpdated}",
            webhookEvent, f.IssueKey, result.TaskCreated, result.StatusUpdated);
        return Ok(result);
    }

    private async Task AcceptJiraTransitionAsync(JsonElement root, CancellationToken ct)
    {
        if (JiraTransitionParser.TryParse(root, out var problem) is not { } transition)
        {
            if (problem is not null) logger.LogWarning("Jira status change not offered to Triggers: {Problem}", problem);
            return;
        }
        if (JiraTransitionParser.DedupeKey(root) is { } dedupeKey)
            await OfferToTriggersAsync(transition, dedupeKey, transition.IssueKey, ct);
    }

    [HttpPost("webhooks/github")]
    public async Task<IActionResult> GitHubWebhook(CancellationToken ct)
    {
        var rawBody = await WebhookAuthAndAudit.ReadRawBodyAsync(Request, ct);
        var (error, eventType, payload) = VerifyAndParseGitHub(rawBody);
        if (error is not null) return error;
        if (eventType is null || payload is null) return Ok();

        using (payload)
        {
            return await WebhookAuthAndAudit.AuditedDispatchAsync(
                webhookEvents, replayLedger, logger, WebhookAuthAndAudit.ReplayKey(rawBody),
                eventType, payload, () => RouteGitHubEventAsync(eventType, payload.RootElement, ct), ct);
        }
    }

    private (IActionResult? Error, string? EventType, JsonDocument? Payload) VerifyAndParseGitHub(string rawBody)
    {
        var webhookSecret = Environment.GetEnvironmentVariable("GITHUB_WEBHOOK_SECRET") ?? configuration["GitHub:WebhookSecret"];
        var auth = WebhookAuthAndAudit.CheckSignature(rawBody, webhookSecret, Request.Headers["X-Hub-Signature-256"].FirstOrDefault());
        if (WebhookAuthAndAudit.RefuseUnlessValid(auth, logger, "GitHub") is { } refusal) return (refusal, null, null);

        var eventType = Request.Headers["X-GitHub-Event"].FirstOrDefault();
        if (string.IsNullOrEmpty(eventType)) return (BadRequest("Missing X-GitHub-Event header"), null, null);
        try { return (null, eventType, JsonDocument.Parse(rawBody)); }
        catch { return (BadRequest("Invalid JSON payload"), null, null); }
    }

    private Task<IActionResult> RouteGitHubEventAsync(string eventType, JsonElement root, CancellationToken ct) =>
        eventType switch
        {
            "pull_request" => HandlePullRequestAsync(root, ct),
            "pull_request_review" => HandlePrReviewAsync(root, ct),
            "issues" => HandleIssueAsync(root, ct),
            "workflow_run" => HandleWorkflowRunAsync(root, ct),
            _ => Task.FromResult<IActionResult>(Ok()),
        };

    private async Task<IActionResult> HandleWorkflowRunAsync(JsonElement root, CancellationToken ct)
    {
        if (WebhookPayloads.TryParseWorkflowRun(root) is { } parsed)
            await OfferToTriggersAsync(parsed.Event, parsed.DedupeKey, parsed.Subject, ct);
        return Ok();
    }

    private async Task<IActionResult> HandleIssueAsync(JsonElement root, CancellationToken ct)
    {
        if (GitHubIssueParser.TryParse(root, out var problem) is not { } issueEvent)
        {
            if (problem is not null) logger.LogWarning("GitHub issue webhook not offered to Triggers: {Problem}", problem);
            return Ok();
        }
        if (GitHubIssueParser.DedupeKey(root) is { } dedupeKey)
            await OfferToTriggersAsync(issueEvent, dedupeKey, $"{issueEvent.Repo}#{issueEvent.IssueNumber}", ct);
        return Ok();
    }

    private async Task<IActionResult> HandlePullRequestAsync(JsonElement root, CancellationToken ct)
    {
        if (WebhookPayloads.TryParsePullRequestTrigger(root) is { } parsed)
            await OfferToTriggersAsync(parsed.Event, parsed.DedupeKey, parsed.Subject, ct);
        return WebhookPayloads.GetStringProp(root, "action") == "closed" ? await DispatchPrClosedAsync(root, ct) : Ok();
    }

    private async Task<IActionResult> DispatchPrClosedAsync(JsonElement root, CancellationToken ct)
    {
        var pr = root.GetProperty("pull_request");
        var prUrl = WebhookPayloads.GetStringProp(pr, "html_url") ?? "";
        var headRef = WebhookPayloads.GetNestedStringProp(pr, "head", "ref") ?? "";
        var merge = WebhookPayloads.ParseMerge(root, pr);
        if (merge is not null)
            await OfferToTriggersAsync(new BranchMergeEvent(merge.Repo, merge.BaseBranch, merge.MergeSha), $"merge:{merge.MergeSha}", $"{merge.Repo}@{merge.BaseBranch}", ct);
        await mediator.Send(new HandlePrClosedCommand(prUrl, headRef, merge is not null ? PrClosure.Merged : PrClosure.ClosedUnmerged), ct);
        return Ok();
    }

    private async Task<IActionResult> HandlePrReviewAsync(JsonElement root, CancellationToken ct)
    {
        if (WebhookPayloads.GetStringProp(root, "action") != "submitted") return Ok();
        var review = root.GetProperty("review");
        if (WebhookPayloads.GetStringProp(review, "state") != "changes_requested") return Ok();

        var ctx = WebhookPayloads.ExtractReviewContext(root, review);
        if (string.IsNullOrEmpty(ctx.RepoName) || string.IsNullOrEmpty(ctx.HeadRef)) return BadRequest();
        if (!WebhookPayloads.ShouldProcessAgentReview(ctx)) return Ok();

        var lineComments = await gitHubPr.GetPrReviewCommentsAsync(ctx.RepoName, ctx.PrNumber, ct);
        var reason = WebhookPayloads.BuildFeedbackReason(ctx.Reviewer, ctx.ReviewBody, lineComments);
        await mediator.Send(new RejectHumanGateCommand(ctx.HeadRef, reason), ct);
        return Ok();
    }

    private Task OfferToTriggersAsync(AttachmentEvent evt, string dedupeKey, string subject, CancellationToken ct) =>
        WebhookAuthAndAudit.ContainIntakeFailureAsync(triggerIntake, logger, evt, dedupeKey, subject, ct);
}
