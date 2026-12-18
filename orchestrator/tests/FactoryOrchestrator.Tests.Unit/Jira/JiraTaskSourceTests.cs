using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Jira;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;
using NSubstitute.ExceptionExtensions;

namespace FactoryOrchestrator.Tests.Unit.Jira;

public sealed class JiraTaskSourceTests
{
    private readonly ITaskSource _inner = Substitute.For<ITaskSource>();
    private readonly IJiraClient _jira = Substitute.For<IJiraClient>();
    private readonly ITaskRepository _repo = Substitute.For<ITaskRepository>();
    private readonly JiraTaskSource _sut;

    public JiraTaskSourceTests()
    {
        var opts = Options.Create(new JiraOptions
        {
            ProjectKey = "PROJ",
            IssueTypeMapping = new Dictionary<string, string>
            {
                ["feature"] = "Story",
                ["bugfix"] = "Bug",
            }
        });
        _sut = new JiraTaskSource(_inner, _jira, _repo, opts,
            NullLogger<JiraTaskSource>.Instance);
    }

    [Fact]
    public async Task CreateAsync_calls_inner_then_mirrors_to_jira()
    {
        var task = new FactoryTask { Title = "Fix bug", Description = "Broken", Repo = "org/repo", LoopRef = "feature@1" };
        _inner.CreateAsync(task, Arg.Any<CancellationToken>()).Returns(task);
        _jira.CreateIssueAsync("PROJ", "Fix bug", "Broken", "Story", null, Arg.Any<CancellationToken>())
             .Returns("PROJ-1");

        var result = await _sut.CreateAsync(task);

        Assert.Equal("PROJ-1", result.JiraIssueKey);
        await _inner.Received(1).CreateAsync(task, Arg.Any<CancellationToken>());
        await _jira.Received(1).CreateIssueAsync("PROJ", "Fix bug", "Broken", "Story", null, Arg.Any<CancellationToken>());
        await _repo.Received(1).UpdateJiraKeyAsync(task.Id, "PROJ-1", Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task CreateAsync_skips_jira_when_key_already_set()
    {
        var task = new FactoryTask { Title = "Exists", JiraIssueKey = "PROJ-99", LoopRef = "feature@1" };
        _inner.CreateAsync(task, Arg.Any<CancellationToken>()).Returns(task);

        await _sut.CreateAsync(task);

        await _jira.DidNotReceive().CreateIssueAsync(
            Arg.Any<string>(), Arg.Any<string>(), Arg.Any<string>(),
            Arg.Any<string>(), Arg.Any<string?>(), Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task CreateAsync_succeeds_even_if_jira_fails()
    {
        var task = new FactoryTask { Title = "Test", Description = "Desc", LoopRef = "feature@1" };
        _inner.CreateAsync(task, Arg.Any<CancellationToken>()).Returns(task);
        _jira.CreateIssueAsync(Arg.Any<string>(), Arg.Any<string>(), Arg.Any<string>(),
            Arg.Any<string>(), Arg.Any<string?>(), Arg.Any<CancellationToken>())
            .ThrowsAsync(new HttpRequestException("Jira down"));

        var result = await _sut.CreateAsync(task);

        Assert.Equal("Test", result.Title);
        Assert.Null(result.JiraIssueKey);
    }

    [Fact]
    public async Task GetByIdAsync_delegates_without_jira_call()
    {
        var id = Guid.NewGuid();
        _inner.GetByIdAsync(id, Arg.Any<CancellationToken>())
              .Returns(Maybe<FactoryTask>.None);

        var result = await _sut.GetByIdAsync(id);

        Assert.False(result.HasValue);
        await _jira.DidNotReceiveWithAnyArgs().GetIssueAsync(default!, default);
    }
}
