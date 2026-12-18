namespace FactoryOrchestrator.Tests.Unit.Architecture;

public class TestProjectArchitectureTests
{
    /// <summary>Enforces ORCH-TEST-R013</summary>
    [Fact]
    public void BareTestProject_MustNotExist()
    {
        var solutionDir = Path.GetFullPath(Path.Combine(
            AppDomain.CurrentDomain.BaseDirectory, "..", "..", "..", "..", ".."));
        var bareProjectDir = Path.Combine(solutionDir, "tests", "FactoryOrchestrator.Tests");

        Assert.False(Directory.Exists(bareProjectDir),
            "Bare FactoryOrchestrator.Tests project should not exist.");
    }

    /// <summary>Enforces ORCH-TEST-R008</summary>
    [Fact]
    public void CharacterizationTestProject_MustNotExist()
    {
        var solutionDir = Path.GetFullPath(Path.Combine(
            AppDomain.CurrentDomain.BaseDirectory, "..", "..", "..", "..", ".."));
        var charProjectDir = Path.Combine(solutionDir, "tests", "FactoryOrchestrator.Tests.Characterization");

        Assert.False(Directory.Exists(charProjectDir),
            "Retired FactoryOrchestrator.Tests.Characterization project should not exist.");
    }
}
