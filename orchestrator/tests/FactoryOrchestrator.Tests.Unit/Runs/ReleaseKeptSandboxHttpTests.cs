using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Tests.Unit.Runs;

/// What a caller of POST /api/runs/{id}/release-kept-sandbox is told for each typed outcome.
public sealed class ReleaseKeptSandboxHttpTests
{
    private static ObjectResult Map(Result<ReleasedSandbox, ReleaseFailure> result) =>
        Assert.IsAssignableFrom<ObjectResult>(ReleaseKeptSandboxHttpMapper.ToActionResult(result));

    private static string Field(ObjectResult response, string name) =>
        (string)response.Value!.GetType().GetProperty(name)!.GetValue(response.Value)!;

    [Fact]
    public void ADeletedSandbox_Is200Released()
    {
        var response = Map(new ReleasedSandbox("cs-1", SandboxRelease.Deleted));

        Assert.Equal(200, response.StatusCode);
        Assert.Equal("released", Field(response, "outcome"));
        Assert.Equal("cs-1", Field(response, "name"));
    }

    [Fact]
    public void AnAlreadyGoneSandbox_Is200AlreadyGone()
    {
        var response = Map(new ReleasedSandbox("cs-1", SandboxRelease.AlreadyGone));

        Assert.Equal(200, response.StatusCode);
        Assert.Equal("already_gone", Field(response, "outcome"));
    }

    [Fact]
    public void AnUnknownRun_Is404()
    {
        var response = Map(new ReleaseFailure(ReleaseFailureKind.RunNotFound, "run x not found"));

        Assert.Equal(404, response.StatusCode);
    }

    [Fact]
    public void ARunWithNothingKept_Is409WithTheDetail()
    {
        var response = Map(new ReleaseFailure(ReleaseFailureKind.NothingKept, "run x has no kept sandbox"));

        Assert.Equal(409, response.StatusCode);
        Assert.Equal("run x has no kept sandbox", Field(response, "detail"));
    }

    [Fact]
    public void ARefusingHost_Is502WithTheDetail()
    {
        var response = Map(new ReleaseFailure(ReleaseFailureKind.HostRefused, "GitHub answered 403"));

        Assert.Equal(502, response.StatusCode);
        Assert.Equal("GitHub answered 403", Field(response, "detail"));
    }
}
