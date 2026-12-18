using System.Text.Json;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class TriggerJsonTests
{
    [Fact]
    public void FiringSpec_RoundTripsOnAKindDiscriminator()
    {
        FiringSpec spec = new FiringSpec.JiraTransition("ABC", "Ready");
        var json = JsonSerializer.Serialize(spec);
        Assert.Contains("\"kind\":\"jira_transition\"", json);
        Assert.Equal(spec, JsonSerializer.Deserialize<FiringSpec>(json));
    }

    [Fact]
    public void Binding_RoundTripsOnAKindDiscriminator()
    {
        TriggerBinding binding = new TriggerBinding.FromEvent("commit_sha");
        var json = JsonSerializer.Serialize(binding);
        Assert.Equal("{\"kind\":\"from_event\",\"field\":\"commit_sha\"}", json);
        Assert.Equal(binding, JsonSerializer.Deserialize<TriggerBinding>(json));
    }
}
