using System.Text.Json;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class BindingValidatorTests
{
    private static readonly FiringSpec Merge = new FiringSpec.BranchMerge("main");
    private static TriggerBinding Value(string v) => new TriggerBinding.Literal(JsonSerializer.SerializeToElement(v));

    [Fact]
    public void AllRequiredBound_FromLiteralAndEvent_IsValid()
    {
        var result = BindingValidator.Validate(
            [new DeclaredParam("stack", true), new DeclaredParam("sha", true), new DeclaredParam("env", false)],
            new Dictionary<string, TriggerBinding> { ["stack"] = Value("dotnet"), ["sha"] = new TriggerBinding.FromEvent("commit_sha") },
            Merge);
        Assert.True(result.IsSuccess);
    }

    [Fact]
    public void UnboundRequiredParam_IsNamed()
    {
        var result = BindingValidator.Validate([new DeclaredParam("stack", true)], new Dictionary<string, TriggerBinding>(), Merge);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
        Assert.Contains("stack", result.Error.Detail);
    }

    [Fact]
    public void BindingAnUndeclaredParam_IsRefused()
    {
        var result = BindingValidator.Validate([], new Dictionary<string, TriggerBinding> { ["stak"] = Value("dotnet") }, Merge);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
        Assert.Contains("stak", result.Error.Detail);
    }

    [Theory]
    [InlineData("sandbox_mode", "codespaces")]
    [InlineData("engine", "pi")]
    public void BindingPlacementTheLoopCannotDeclare_IsAccepted(string name, string value)
    {
        var result = BindingValidator.Validate([], new Dictionary<string, TriggerBinding> { [name] = Value(value) }, Merge);
        Assert.True(result.IsSuccess);
    }

    [Fact]
    public void BindingKeepSandboxOnFailureTrueLiteral_IsAcceptedWithoutBeingDeclared()
    {
        var keep = new TriggerBinding.Literal(JsonSerializer.SerializeToElement(true));
        var result = BindingValidator.Validate([], new Dictionary<string, TriggerBinding> { ["keep_sandbox_on_failure"] = keep }, Merge);
        Assert.True(result.IsSuccess);
    }

    [Fact]
    public void BindingKeepSandboxOnFailureFalseLiteral_IsAccepted()
    {
        var keep = new TriggerBinding.Literal(JsonSerializer.SerializeToElement(false));
        var result = BindingValidator.Validate([], new Dictionary<string, TriggerBinding> { ["keep_sandbox_on_failure"] = keep }, Merge);
        Assert.True(result.IsSuccess);
    }

    [Fact]
    public void BindingKeepSandboxOnFailureFromEvent_IsRefusedBecauseAnEventAuthorMustNotChooseIt()
    {
        var result = BindingValidator.Validate(
            [], new Dictionary<string, TriggerBinding> { ["keep_sandbox_on_failure"] = new TriggerBinding.FromEvent("issue_title") }, Merge);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
        Assert.Contains("keep_sandbox_on_failure", result.Error.Detail);
        Assert.Contains("true or false", result.Error.Detail);
    }

    [Theory]
    [InlineData("yes")]
    [InlineData("true")]
    public void BindingKeepSandboxOnFailureStringLiteral_IsRefused(string text)
    {
        var result = BindingValidator.Validate([], new Dictionary<string, TriggerBinding> { ["keep_sandbox_on_failure"] = Value(text) }, Merge);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
        Assert.Contains("true or false", result.Error.Detail);
    }

    [Fact]
    public void BindingKeepSandboxOnFailureNumberLiteral_IsRefused()
    {
        var keep = new TriggerBinding.Literal(JsonSerializer.SerializeToElement(1));
        var result = BindingValidator.Validate([], new Dictionary<string, TriggerBinding> { ["keep_sandbox_on_failure"] = keep }, Merge);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
    }

    [Fact]
    public void FromEventNamingAFieldTheEventDoesNotSupply_IsRefused()
    {
        var result = BindingValidator.Validate(
            [new DeclaredParam("ticket", true)],
            new Dictionary<string, TriggerBinding> { ["ticket"] = new TriggerBinding.FromEvent("issue_key") },
            Merge);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
        Assert.Contains("issue_key", result.Error.Detail);
    }

    [Fact]
    public void FromEventOnAManualTrigger_IsAcceptedAndCheckedAtFireTime()
    {
        var result = BindingValidator.Validate(
            [new DeclaredParam("sha", true)],
            new Dictionary<string, TriggerBinding> { ["sha"] = new TriggerBinding.FromEvent("commit_sha") },
            new FiringSpec.Manual());
        Assert.True(result.IsSuccess);
    }
}
