using FactoryOrchestrator.Application.Runs;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class SubmissionResolverTests
{
    private readonly KnownLoopsPinResolver _pins = new();

    private static SubmitRunRequest Request(string loop, IReadOnlyDictionary<string, object?>? parameters = null) =>
        new("acme", null, "do it", "o/r", loop, "team", parameters);

    [Fact]
    public async Task A_known_loop_resolves_to_its_pin_id_and_hash_with_the_requested_namespace_and_params()
    {
        var pin = _pins.Teach("build@1.0.0");
        var parameters = new Dictionary<string, object?> { ["depth"] = 3 };

        var resolved = await new SubmissionResolver(_pins).ResolveAsync(Request("build@1.0.0", parameters), default);

        Assert.Equal(new ResolvedSubmission(pin.PinId, pin.ContentHash), resolved.Value);
        var cut = Assert.Single(_pins.Cuts);
        Assert.Equal(("build@1.0.0", "team"), (cut.Loop, cut.Namespace));
        Assert.Equal(3, cut.Params["depth"]);
    }

    [Fact]
    public async Task A_sandbox_mode_on_the_request_is_bound_into_the_pin_params_as_lowercase_sandbox_mode()
    {
        _pins.Teach("build@1.0.0");
        var parameters = new Dictionary<string, object?> { ["stack"] = "python" };
        var req = Request("build@1.0.0", parameters) with { SandboxMode = "Local" };

        await new SubmissionResolver(_pins).ResolveAsync(req, default);

        var cut = Assert.Single(_pins.Cuts);
        Assert.Equal("local", cut.Params["sandbox_mode"]);
        Assert.Equal("python", cut.Params["stack"]);
    }

    [Fact]
    public void A_request_with_neither_params_nor_sandbox_mode_has_no_loop_params()
    {
        Assert.Null(Request("build@1.0.0").EffectiveLoopParams());
    }

    [Fact]
    public async Task An_unknown_loop_is_PinUnresolved()
    {
        var resolved = await new SubmissionResolver(_pins).ResolveAsync(Request("ghost@1.0.0"), default);

        Assert.Equal(SubmitRunError.PinUnresolved, resolved.Error.Kind);
        Assert.Equal("loop ghost@1.0.0 did not resolve to a pin: no loop ghost@1.0.0", resolved.Error.Detail);
    }

    [Theory]
    [InlineData("")]
    [InlineData("  ")]
    public async Task A_blank_loop_is_an_invalid_submission_and_cuts_no_pin(string loop)
    {
        var resolved = await new SubmissionResolver(_pins).ResolveAsync(Request(loop), default);

        Assert.Equal(SubmitRunError.InvalidSubmission, resolved.Error.Kind);
        Assert.Empty(_pins.Cuts);
    }
}
