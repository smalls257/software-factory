using System.Text.Json;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Infrastructure.Composition;

// Wire shape agreed with the Python side (Task A4, context-service `/pins`).
// This is the resolved, hashed closure a run pins to -- stack lives in
// BoundParams because the Loop definition itself no longer carries it: one Loop
// serves every stack, and the stack is bound per run when the Pin is cut.

public sealed record Pin(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("namespace")] string Namespace,
    [property: JsonPropertyName("loop")] PinLoopRef Loop,
    [property: JsonPropertyName("loop_version_id")] Guid LoopVersionId,
    [property: JsonPropertyName("bound_params")] Dictionary<string, JsonElement> BoundParams,
    [property: JsonPropertyName("closure")] PinClosure Closure,
    [property: JsonPropertyName("content_hash")] string ContentHash);

public sealed record PinLoopRef(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("version")] int Version);

public sealed record PinClosure(
    [property: JsonPropertyName("entry_node")] string EntryNode,
    [property: JsonPropertyName("nodes")] List<PinNode> Nodes,
    [property: JsonPropertyName("edges")] List<PinEdge> Edges,
    // The cycle budget and the carry's declared name list travel inside the
    // hashed closure, not joined from loop_versions at read: they decide what
    // the run does, so a pin whose hash did not cover them would let two
    // identically-hashed pins run different budgets (design Fork 7).
    [property: JsonPropertyName("repeat_config")] JsonElement? RepeatConfig = null,
    [property: JsonPropertyName("outputs")] List<string>? Outputs = null);

// Kind is a string, not an enum: Phase C introduces "loop" as a legitimate
// kind (nested loops), and an enum would force every future kind through a
// deploy of this assembly before the wire contract could even express it.
public sealed record PinNode(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("kind")] string Kind,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("version")] int Version,
    [property: JsonPropertyName("config")] JsonElement Config,
    // Present only on kind: "loop" nodes. Carried in slice 5 so the parent
    // holds everything a child run needs without a second pin cut mid-run;
    // executed in slice 5b.
    [property: JsonPropertyName("closure")] PinClosure? Closure = null);

public sealed record PinEdge(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("target")] string Target,
    [property: JsonPropertyName("condition")] JsonElement? Condition);
