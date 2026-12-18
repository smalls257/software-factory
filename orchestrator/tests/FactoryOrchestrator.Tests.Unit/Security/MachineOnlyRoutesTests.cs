using System.Security.Claims;
using System.Reflection;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Api.Security;
using Microsoft.AspNetCore.Authorization;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Tests.Unit.Security;

public class MachineOnlyRoutesTests
{
    private static ClaimsPrincipal Principal(CallerKind kind) => new(new ClaimsIdentity(
        [new Claim(ClaimTypes.Role, kind.ToString())], ApiKeyAuthenticationOptions.Scheme));

    private static async Task<bool> Allowed(string? policy, CallerKind kind)
    {
        var services = new ServiceCollection().AddLogging();
        CallerIdentityRegistration.AddCallerIdentity(services, new ConfigurationBuilder().Build());
        using var provider = services.BuildServiceProvider();
        var options = provider.GetRequiredService<Microsoft.Extensions.Options.IOptions<AuthorizationOptions>>().Value;
        var chosen = policy is null ? options.FallbackPolicy! : options.GetPolicy(policy)!;
        var result = await provider.GetRequiredService<IAuthorizationService>()
            .AuthorizeAsync(Principal(kind), null, chosen.Requirements);
        return result.Succeeded;
    }

    [Fact]
    public async Task MachineOnlyPolicy_RefusesOperator() =>
        Assert.False(await Allowed(CallerIdentityRegistration.MachineOnly, CallerKind.Operator));

    [Fact]
    public async Task MachineOnlyPolicy_AcceptsMachine() =>
        Assert.True(await Allowed(CallerIdentityRegistration.MachineOnly, CallerKind.Machine));

    [Fact]
    public async Task DefaultPolicy_AcceptsOperator() =>
        Assert.True(await Allowed(null, CallerKind.Operator));

    [Fact]
    public void CycleLeaseController_IsMachineOnly() =>
        Assert.Equal(CallerIdentityRegistration.MachineOnly,
            typeof(WorkerCyclesController).GetCustomAttribute<AuthorizeAttribute>()!.Policy);

    [Fact]
    public void WorkerReadinessReport_IsMachineOnly_WhileListStaysOperatorReadable()
    {
        var report = typeof(WorkerReadinessController).GetMethod(nameof(WorkerReadinessController.Report))!;
        var list = typeof(WorkerReadinessController).GetMethod(nameof(WorkerReadinessController.List))!;
        Assert.Equal(CallerIdentityRegistration.MachineOnly, report.GetCustomAttribute<AuthorizeAttribute>()!.Policy);
        Assert.Null(list.GetCustomAttribute<AuthorizeAttribute>());
    }
}
