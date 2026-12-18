using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Composition;

namespace FactoryOrchestrator.Tests.Unit.Runs;

/// A malformed loop ref is the submitter's mistake: it must come back as a named 400, not an empty 500.
public class LoopRefGrammarTests
{
    private static SubmitRunRequest Request(string loop) => new("acme", null, "do it", "o/r", loop, "team", null);

    [Theory]
    [InlineData("local/build_feature")]
    [InlineData("build_feature@latest")]
    [InlineData("@6")]
    public async Task A_loop_ref_without_an_integer_version_is_an_invalid_submission_that_names_the_grammar(string loop)
    {
        var resolver = new SubmissionResolver(new PinResolver(new NoCutsPinClient()));

        var resolved = await resolver.ResolveAsync(Request(loop), default);

        Assert.Equal(SubmitRunError.InvalidSubmission, resolved.Error.Kind);
        Assert.Equal($"loop ref '{loop}' must be 'name@version' with an exact integer version", resolved.Error.Detail);
    }

    private sealed class NoCutsPinClient : IPinClient
    {
        public Task<Pin> CutPinAsync(LoopRef loopRef, string @namespace, IReadOnlyDictionary<string, object?> parameters, CancellationToken ct = default) =>
            throw new InvalidOperationException("a malformed loop ref must be refused before any pin is cut");

        public Task<Pin> GetPinAsync(Guid pinId, CancellationToken ct = default) =>
            throw new InvalidOperationException("resolving a submission never reads a pin back");
    }
}
