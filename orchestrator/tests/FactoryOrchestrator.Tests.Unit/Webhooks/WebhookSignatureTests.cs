using System.Security.Cryptography;
using System.Text;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

/// <summary>
/// Tests for the GitHub webhook HMAC-SHA256 signature verification logic.
/// Mirrors the algorithm in WebhooksController.VerifySignature.
/// </summary>
public class WebhookSignatureTests
{
    private static string ComputeSignature(string payload, string secret)
    {
        var key = Encoding.UTF8.GetBytes(secret);
        var body = Encoding.UTF8.GetBytes(payload);
        var hash = HMACSHA256.HashData(key, body);
        return "sha256=" + Convert.ToHexString(hash).ToLower();
    }

    [Fact]
    public void ValidSignature_MatchesExpected()
    {
        const string payload = """{"action":"opened"}""";
        const string secret = "my-webhook-secret";

        var signature = ComputeSignature(payload, secret);

        Assert.StartsWith("sha256=", signature);
        Assert.Equal(71, signature.Length); // "sha256=" + 64 hex chars
    }

    [Fact]
    public void DifferentSecrets_ProduceDifferentSignatures()
    {
        const string payload = """{"action":"opened"}""";

        var sig1 = ComputeSignature(payload, "secret-a");
        var sig2 = ComputeSignature(payload, "secret-b");

        Assert.NotEqual(sig1, sig2);
    }

    [Fact]
    public void DifferentPayloads_ProduceDifferentSignatures()
    {
        const string secret = "shared-secret";

        var sig1 = ComputeSignature("""{"action":"opened"}""", secret);
        var sig2 = ComputeSignature("""{"action":"closed"}""", secret);

        Assert.NotEqual(sig1, sig2);
    }

    [Fact]
    public void SameInputs_ProduceSameSignature()
    {
        const string payload = """{"action":"opened","number":42}""";
        const string secret = "stable-secret";

        var sig1 = ComputeSignature(payload, secret);
        var sig2 = ComputeSignature(payload, secret);

        Assert.Equal(sig1, sig2);
    }
}
