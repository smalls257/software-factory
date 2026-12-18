using FactoryOrchestrator.Infrastructure.ProcessBuilders;

namespace FactoryOrchestrator.Tests.Unit.HelperEnv;

// Helper sessions (Terminal/Copilot) run on the orchestrator host, which holds no secret
// values: workers do. A provider whose key is a secret:// reference cannot be resolved here,
// so it must be refused loudly instead of handing the literal reference to the model client
// as if it were an API key.
public class HelperProviderEnvTests
{
    [Fact]
    public void ForHelper_PassesKeylessProvider()
    {
        var env = new Dictionary<string, string> { ["MODEL_API_KEY"] = "local", ["PI_BASE_URL"] = "http://x" };

        var result = HelperProviderEnv.ForHelper(env, "local-llama");

        Assert.True(result.IsSuccess);
        Assert.Equal("local", result.Value["MODEL_API_KEY"]);
    }

    [Fact]
    public void ForHelper_RefusesRefNamingSecret()
    {
        var env = new Dictionary<string, string> { ["MODEL_API_KEY"] = "secret://model_api_key" };

        var result = HelperProviderEnv.ForHelper(env, "hosted");

        Assert.True(result.IsFailure);
        Assert.Contains("model_api_key", result.Error);
        Assert.Contains("held by workers", result.Error);
        Assert.Contains("hosted", result.Error);
    }

    [Fact]
    public void ForHelper_NamesTheSecretCanonically()
    {
        var env = new Dictionary<string, string> { ["K"] = "secret://Model_API_Key" };

        var result = HelperProviderEnv.ForHelper(env, "hosted");

        Assert.Contains("model_api_key", result.Error);
    }
}
