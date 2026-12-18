using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

public class HandleJiraWebhookTests
{
    private readonly List<FactoryTask> _tasks = [];
    private readonly List<Project> _projects = [];
    private readonly HandleJiraWebhookHandler _sut;

    public HandleJiraWebhookTests()
    {
        var source = MethodStub.Of<ITaskSource>(
            ("CreateAsync", (FactoryTask t, CancellationToken ct) => { _tasks.Add(t); return t; }));
        var repo = MethodStub.Of<ITaskRepository>(
            ("GetByJiraKeyAsync", (string key, CancellationToken ct) =>
                _tasks.FirstOrDefault(t => t.JiraIssueKey == key) is { } found ? Maybe.From(found) : Maybe<FactoryTask>.None));
        var projects = MethodStub.Of<IProjectRepository>(
            ("FindActiveByRepoAsync", (string r, CancellationToken ct) =>
                (IReadOnlyList<Project>)_projects.Where(p => p.Repos.Any(pr => pr.Repo == r)).ToList()));
        _sut = new HandleJiraWebhookHandler(source, repo, projects, NullLogger<HandleJiraWebhookHandler>.Instance);
    }

    [Fact]
    public async Task Issue_created_creates_a_held_task_in_the_repos_project()
    {
        var project = new Project { Id = Guid.NewGuid(), Repos = [new ProjectRepo { Repo = "org/repo" }] };
        _projects.Add(project);

        var result = await _sut.Handle(new HandleJiraWebhookCommand(
            "PROJ-1", "Fix login", "Broken", "To Do", "Story", "issue_created", "org/repo"), default);

        Assert.True(result.TaskCreated);
        var created = Assert.Single(_tasks);
        Assert.Equal(("PROJ-1", "Fix login", "org/repo", project.Id, FactoryTaskStatus.Hold),
            (created.JiraIssueKey, created.Title, created.Repo, created.ProjectId, created.Status));
    }

    [Fact]
    public async Task Duplicate_issue_created_creates_no_second_task()
    {
        _tasks.Add(new FactoryTask { Id = Guid.NewGuid(), JiraIssueKey = "PROJ-1" });

        var result = await _sut.Handle(new HandleJiraWebhookCommand(
            "PROJ-1", "Fix login", "", "To Do", "Story", "issue_created", "org/repo"), default);

        Assert.False(result.TaskCreated);
        Assert.Single(_tasks);
    }

    [Fact]
    public async Task Issue_without_a_matching_repo_project_creates_nothing()
    {
        var result = await _sut.Handle(new HandleJiraWebhookCommand(
            "PROJ-1", "Fix login", "", "To Do", "Story", "issue_created", "", "PROJ"), default);

        Assert.False(result.TaskCreated);
        Assert.Empty(_tasks);
    }

    [Fact]
    public async Task Issue_updated_for_an_existing_task_reports_StatusUpdated()
    {
        _tasks.Add(new FactoryTask { Id = Guid.NewGuid(), JiraIssueKey = "PROJ-1" });

        var result = await _sut.Handle(new HandleJiraWebhookCommand(
            "PROJ-1", "Fix login", "", "Done", "Story", "issue_updated", "org/repo"), default);

        Assert.Equal((false, true), (result.TaskCreated, result.StatusUpdated));
    }
}
