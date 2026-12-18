using System.Text.Json;
using FactoryOrchestrator.Infrastructure.Composition;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit.Composition;

/// <summary>
/// The pin closure wire contract: the repeat budget, declared outputs and nested sub-closures
/// must survive deserialization, because the cycle terminator reads them off the closure and a
/// silently dropped field would run a loop with the wrong budget (Silent Fallback at the seam).
/// </summary>
public class PinWireContractGoldenTests
{
    [Fact]
    public void ClosureCarriesRepeatConfigOutputsAndNestedSubClosures()
    {
        const string json = """
        {
          "entry_node": "coder",
          "nodes": [
            {"id": "coder", "kind": "agent", "name": "coder", "version": 1, "config": {}},
            {"id": "inner", "kind": "loop", "name": "inner", "version": 1, "config": {},
             "closure": {"entry_node": "reviewer", "nodes": [], "edges": [],
                         "repeat_config": null, "outputs": ["pr_url"]}}
          ],
          "edges": [],
          "repeat_config": {"max_cycles": 3},
          "outputs": ["branch", "pr_url"]
        }
        """;

        var closure = JsonSerializer.Deserialize<PinClosure>(json)!;

        Assert.Equal(3, closure.RepeatConfig!.Value.GetProperty("max_cycles").GetInt32());
        Assert.Equal(new[] { "branch", "pr_url" }, closure.Outputs);
        Assert.Equal("reviewer", closure.Nodes[1].Closure!.EntryNode);
    }
}
