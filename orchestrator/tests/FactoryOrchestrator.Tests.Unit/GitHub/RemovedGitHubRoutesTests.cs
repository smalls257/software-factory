using System.Reflection;
using FactoryOrchestrator.Api.Controllers;
using Microsoft.AspNetCore.Mvc.Routing;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

// The orchestrator stops handing GitHub tokens out: workers mint their own (worker-owned
// secrets). A route that still answers would let a stale worker keep fetching the raw PAT, so
// the guard is that no controller declares the route at all (an unrouted path is a 404).
public class RemovedGitHubRoutesTests
{
    private static IEnumerable<string> DeclaredRoutes() =>
        typeof(GitHubController).Assembly.GetTypes()
            .Where(t => typeof(Microsoft.AspNetCore.Mvc.ControllerBase).IsAssignableFrom(t))
            .SelectMany(t => t.GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
            .SelectMany(m => m.GetCustomAttributes<HttpMethodAttribute>())
            .Select(a => a.Template ?? "");

    [Fact]
    public void RegistryToken_Route_Is_404()
    {
        Assert.DoesNotContain(DeclaredRoutes(), r => r.Contains("registry-token"));
    }
}
