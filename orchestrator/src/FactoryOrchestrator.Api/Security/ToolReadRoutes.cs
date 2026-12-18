using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Http;

namespace FactoryOrchestrator.Api.Security;

/// <summary>
/// The only routes a helper container's session token may read: the ones its MCP tools call
/// (factory/mcp_servers/helper_tools/read_tools.py). Each is one id deep, so run logs, GitHub
/// proxy reads and other projects' file trees stay closed to a prompt-injected helper.
/// </summary>
public static partial class ToolReadRoutes
{
    public static bool Permits(PathString path) => AllowedPath().IsMatch(path.Value ?? "");

    [GeneratedRegex(@"^/api/(attention|tasks|(projects|tasks|runs)/[A-Za-z0-9-]+)/?$", RegexOptions.IgnoreCase)]
    private static partial Regex AllowedPath();
}
