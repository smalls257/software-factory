using Microsoft.Extensions.Configuration;

namespace FactoryOrchestrator.Tests.Unit.Security;

public class AllowedHostsTests
{
    [Fact]
    public void ShippedAllowedHosts_NamesLoopbackOnly_SoARebindingHostIsRefused()
    {
        var config = new ConfigurationBuilder()
            .SetBasePath(AppContext.BaseDirectory).AddJsonFile("appsettings.json").Build();

        var hosts = config["AllowedHosts"]!.Split(';');

        Assert.DoesNotContain("*", hosts);
        Assert.Equal(["localhost", "127.0.0.1", "[::1]"], hosts);
    }
}
