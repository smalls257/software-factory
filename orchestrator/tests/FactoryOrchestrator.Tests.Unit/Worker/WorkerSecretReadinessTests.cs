using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Tests.Unit.Worker;

public class WorkerSecretReadinessTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 18, 10, 0, 0, TimeSpan.Zero);

    private static CSharpFunctionalExtensions.Result<WorkerSecretReadiness> Validate(
        IReadOnlyList<string> names, string? workerId = "factory-worker-1", IReadOnlyList<string>? sources = null) =>
        WorkerSecretReadiness.Validate(workerId, names, "app", sources ?? ["file"], Now);

    [Fact]
    public void Validate_AcceptsValidNames_AndCanonicalizesToLowercase()
    {
        var result = Validate(["Model_Api_Key", "github_token"]);

        Assert.True(result.IsSuccess);
        Assert.Equal(["model_api_key", "github_token"], result.Value.SecretNames);
    }

    [Theory]
    [InlineData("1starts_with_digit")]
    [InlineData("has-dash")]
    [InlineData("")]
    public void Validate_RefusesInvalidName(string name)
    {
        var result = Validate(["model_api_key", name]);

        Assert.True(result.IsFailure);
        Assert.Equal("secret name #2 is not a valid name", result.Error);
    }

    [Fact]
    public void Validate_RefusesTokenShapedName()
    {
        // A worker that sent a value in the names slot must be refused, and the value must not echo back.
        var token = "ghp_" + new string('a', 36);

        var result = Validate([token]);

        Assert.True(result.IsFailure);
        Assert.DoesNotContain(token, result.Error);
    }

    [Fact]
    public void Validate_RefusesMoreThan256Names()
    {
        var names = Enumerable.Range(0, 257).Select(i => $"secret_{i}").ToList();

        Assert.True(Validate(names).IsFailure);
        Assert.True(Validate(names.Take(256).ToList()).IsSuccess);
    }

    [Fact]
    public void Validate_RefusesMissingWorkerId()
    {
        Assert.True(Validate(["a"], workerId: " ").IsFailure);
    }

    [Fact]
    public void Validate_DeduplicatesNames()
    {
        Assert.Equal(["a"], Validate(["a", "A"]).Value.SecretNames);
    }
}
