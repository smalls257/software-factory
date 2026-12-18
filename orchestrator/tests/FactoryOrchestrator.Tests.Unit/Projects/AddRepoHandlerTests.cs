using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Projects;

public class RepoUrlResolverTests
{
    [Theory]
    [InlineData("example-org/test-repo", "https://github.com/example-org/test-repo.git")]
    [InlineData("octocat/hello-world", "https://github.com/octocat/hello-world.git")]
    [InlineData(" owner/name ", "https://github.com/owner/name.git")] // trims surrounding whitespace
    public void DeriveFromSlug_ValidSlug_ReturnsGithubSshUrl(string slug, string expected)
    {
        Assert.Equal(expected, RepoUrlResolver.DeriveFromSlug(slug));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("no-slash")]
    [InlineData("too/many/parts")]
    [InlineData("/missing-owner")]
    [InlineData("missing-name/")]
    public void DeriveFromSlug_MalformedSlug_ReturnsNull(string? slug)
    {
        Assert.Null(RepoUrlResolver.DeriveFromSlug(slug));
    }
}

public class AddRepoHandlerTests
{
    private readonly IProjectRepository _projects = Substitute.For<IProjectRepository>();
    private readonly AddRepoHandler _sut;
    private static readonly Guid _projectId = Guid.NewGuid();

    public AddRepoHandlerTests()
    {
        _sut = new AddRepoHandler(_projects);
        _projects.GetByIdAsync(_projectId, Arg.Any<CancellationToken>())
            .Returns(Maybe<Project>.From(new Project { Id = _projectId }));
    }

    [Fact]
    public async Task AddRepo_ThrowsKeyNotFound_WhenProjectMissing()
    {
        _projects.GetByIdAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
            .Returns(Maybe<Project>.None);

        var cmd = new AddRepoCommand(_projectId, "owner/name");

        await Assert.ThrowsAsync<KeyNotFoundException>(() => _sut.Handle(cmd, default).AsTask());
    }

    // Regression: project_repos rows with NULL repo_url cause Python pipeline
    // to skip sandbox provisioning, then coder crashes with NoneType TypeError
    // when subprocess.run gets a None container_id arg. Derive the URL here so
    // the failure can never reach that path.
    [Fact]
    public async Task AddRepo_DerivesRepoUrl_WhenCallerOmits()
    {
        var cmd = new AddRepoCommand(_projectId, "example-org/test-repo", RepoUrl: null);

        await _sut.Handle(cmd, default);

        await _projects.Received(1).AddRepoAsync(
            Arg.Is<ProjectRepo>(r => r.RepoUrl == "https://github.com/example-org/test-repo.git"),
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task AddRepo_DerivesRepoUrl_WhenCallerSendsEmptyString()
    {
        var cmd = new AddRepoCommand(_projectId, "owner/name", RepoUrl: "");

        await _sut.Handle(cmd, default);

        await _projects.Received(1).AddRepoAsync(
            Arg.Is<ProjectRepo>(r => r.RepoUrl == "https://github.com/owner/name.git"),
            Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task AddRepo_KeepsExplicitRepoUrl_WhenCallerProvidesOne()
    {
        var cmd = new AddRepoCommand(_projectId, "owner/name",
            RepoUrl: "https://gitlab.example.com/owner/name.git");

        await _sut.Handle(cmd, default);

        await _projects.Received(1).AddRepoAsync(
            Arg.Is<ProjectRepo>(r => r.RepoUrl == "https://gitlab.example.com/owner/name.git"),
            Arg.Any<CancellationToken>());
    }
}
