using System.Text.Json;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core.Attachments;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

// F-04: issue and PR text becomes the agent's instructions, so who wrote it decides whether a run starts.
public class AuthorGatedTriggerTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryTriggerRuntime _runtime;
    private readonly StubRunSubmitter _submitter = new();

    public AuthorGatedTriggerTests() => _runtime = new InMemoryTriggerRuntime(_triggers, _firings);

    private TriggerEventIntake Intake => new(
        _triggers, _firings, new InMemoryReceipts(),
        new TriggerFiringEngine(_runtime, _submitter, _firings, NullLogger<TriggerFiringEngine>.Instance),
        NullLogger<TriggerEventIntake>.Instance);

    private void Seed(FiringSpec firing)
    {
        var trigger = new Trigger(Guid.NewGuid(), Guid.NewGuid(), "t", "l@1", "acme/api",
            new Dictionary<string, TriggerBinding> { ["p"] = new TriggerBinding.FromEvent("repo") },
            firing, TriggerState.Active, TriggerApproval.None, TriggerConcurrency.Serialize, DateTime.UtcNow, DateTime.UtcNow);
        _triggers.Rows[trigger.Id] = trigger;
    }

    private static GitHubIssueEvent IssueBy(string login, string association) =>
        new("acme/api", "7", "Title", "Body", "https://github.com/acme/api/issues/7", "factory", "opened", login, association);

    [Fact]
    public async Task IssueFromAStranger_IsRecordedAsSkippedWithTheReason_AndStartsNoRun()
    {
        Seed(new FiringSpec.GitHubIssue());
        var report = await Intake.AcceptAsync(IssueBy("mallory", "NONE"), "issue:7", default);
        Assert.Equal(1, report.Skipped);
        var firing = Assert.Single(_firings.Rows.Values);
        Assert.Equal(FiringOutcome.SkippedUntrustedAuthor, firing.Outcome);
        Assert.Contains("mallory", firing.OutcomeDetail);
        Assert.Empty(_submitter.Submitted);
    }

    [Fact]
    public async Task IssueFromACollaborator_StartsARun()
    {
        Seed(new FiringSpec.GitHubIssue());
        var report = await Intake.AcceptAsync(IssueBy("dev", "COLLABORATOR"), "issue:7", default);
        Assert.Equal(1, report.Started);
        Assert.Single(_submitter.Submitted);
    }

    [Fact]
    public async Task ListedContributor_StartsARun_AndAnUnlistedOwnerDoesNot()
    {
        Seed(new FiringSpec.GitHubIssue(AllowedAuthors: ["vetted-contrib"]));
        Assert.Equal(1, (await Intake.AcceptAsync(IssueBy("vetted-contrib", "CONTRIBUTOR"), "issue:7", default)).Started);
        Assert.Equal(1, (await Intake.AcceptAsync(IssueBy("owner", "OWNER"), "issue:8", default)).Skipped);
    }

    [Fact]
    public async Task PullRequestFromAStranger_IsSkipped()
    {
        Seed(new FiringSpec.PullRequest());
        var pr = new PullRequestEvent("acme/api", "3", "t", "b", "u", "opened", "feat/x", "main", "sha", "mallory", "", "FIRST_TIME_CONTRIBUTOR");
        var report = await Intake.AcceptAsync(pr, "pr:3", default);
        Assert.Equal(1, report.Skipped);
        Assert.Empty(_submitter.Submitted);
    }

    [Fact]
    public void SpecWithAllowedAuthors_RoundTripsThroughJson()
    {
        FiringSpec spec = new FiringSpec.GitHubIssue("factory", "opened", ["a", "b"]);
        var back = (FiringSpec.GitHubIssue)JsonSerializer.Deserialize<FiringSpec>(JsonSerializer.Serialize(spec))!;
        Assert.Equal(["a", "b"], back.AllowedAuthors);
    }

    [Fact]
    public void IssueParser_CarriesTheAuthorAndTheirAssociation()
    {
        var root = JsonDocument.Parse("""
            {"action":"opened","repository":{"full_name":"acme/api"},
             "issue":{"id":1,"number":7,"title":"t","user":{"login":"mallory"},"author_association":"NONE"}}
            """).RootElement;
        var evt = GitHubIssueParser.TryParse(root)!;
        Assert.Equal("mallory", evt.Author);
        Assert.Equal("NONE", evt.AuthorAssociation);
    }
}
