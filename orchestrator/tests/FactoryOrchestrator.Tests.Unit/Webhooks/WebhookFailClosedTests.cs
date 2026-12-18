using System.Text;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

/// A webhook with no configured secret must be refused (503), never waved through.
public class WebhookFailClosedTests
{
    private const string Body = "{}";

    private static HttpContext Ctx(string? factoryWebhookToken = null, string? signature = null, string? ghEvent = null)
    {
        var ctx = new DefaultHttpContext();
        ctx.Request.Body = new MemoryStream(Encoding.UTF8.GetBytes(Body));
        if (factoryWebhookToken is not null) ctx.Request.Headers["X-Factory-Webhook-Token"] = factoryWebhookToken;
        if (signature is not null) ctx.Request.Headers["X-Hub-Signature-256"] = signature;
        if (ghEvent is not null) ctx.Request.Headers["X-GitHub-Event"] = ghEvent;
        return ctx;
    }

    private static IConfiguration Config(params (string Key, string Value)[] values) =>
        new ConfigurationBuilder().AddInMemoryCollection(values.ToDictionary(v => v.Key, v => (string?)v.Value)).Build();

    private static AlertWebhooksController Alert(IConfiguration config, HttpContext ctx) =>
        new(null!, config, NullLogger<AlertWebhooksController>.Instance) { ControllerContext = new ControllerContext { HttpContext = ctx } };

    private static WebhooksController Hooks(IConfiguration config, HttpContext ctx)
    {
        return new WebhooksController(Substitute.For<IGitHubPrService>(), Substitute.For<Mediator.IMediator>(), config,
            Substitute.For<IWebhookEventRepository>(), Substitute.For<IWebhookReplayLedger>(), null!, NullLogger<WebhooksController>.Instance)
        { ControllerContext = new ControllerContext { HttpContext = ctx } };
    }

    private static void AssertStatus(int expected, IActionResult result) =>
        Assert.Equal(expected, Assert.IsAssignableFrom<ObjectResult>(result).StatusCode);

    [Fact]
    public async Task Alert_WithNoSecretConfigured_Returns503()
    {
        var result = await Alert(Config(), Ctx()).ReceiveAlert(CancellationToken.None);
        AssertStatus(503, result);
    }

    [Fact]
    public async Task Alert_WithWrongToken_Returns401()
    {
        var result = await Alert(Config(("Factory:WebhookSecret", "s3cret")), Ctx(factoryWebhookToken: "nope")).ReceiveAlert(CancellationToken.None);
        Assert.IsType<UnauthorizedObjectResult>(result);
    }

    [Fact]
    public async Task Jira_WithNoSecretConfigured_Returns503()
    {
        var result = await Hooks(Config(), Ctx()).JiraWebhook(CancellationToken.None);
        AssertStatus(503, result);
    }

    [Fact]
    public async Task Jira_WithBadSignature_Returns401()
    {
        var result = await Hooks(Config(("Jira:WebhookSecret", "s3cret")), Ctx()).JiraWebhook(CancellationToken.None);
        Assert.IsType<UnauthorizedObjectResult>(result);
    }

    [Fact]
    public async Task GitHub_WithNeitherCredentialConfigured_Returns503()
    {
        var result = await Hooks(Config(), Ctx(ghEvent: "ping")).GitHubWebhook(CancellationToken.None);
        AssertStatus(503, result);
    }

    [Fact]
    public async Task GitHub_WithWrongSignature_Returns401()
    {
        var result = await Hooks(Config(("GitHub:WebhookSecret", "right")), Ctx(signature: Sign("wrong"), ghEvent: "ping")).GitHubWebhook(CancellationToken.None);
        Assert.IsType<UnauthorizedObjectResult>(result);
    }

    [Fact]
    public async Task GitHub_WithCorrectSignature_IsAccepted()
    {
        var result = await Hooks(Config(("GitHub:WebhookSecret", "right")), Ctx(signature: Sign("right"), ghEvent: "ping")).GitHubWebhook(CancellationToken.None);
        Assert.IsType<OkResult>(result);
    }

    private static string Sign(string secret) =>
        "sha256=" + Convert.ToHexString(System.Security.Cryptography.HMACSHA256.HashData(
            Encoding.UTF8.GetBytes(secret), Encoding.UTF8.GetBytes(Body))).ToLowerInvariant();
}
