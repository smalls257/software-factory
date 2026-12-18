using System.Text;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.Jira;

// Encodes email:token as Basic auth credential per Atlassian REST API spec.
public sealed class TokenAuthProvider(IOptions<JiraOptions> options, string token) : IJiraAuthProvider
{
    public Task<string> GetTokenAsync(CancellationToken ct = default) =>
        Task.FromResult(
            Convert.ToBase64String(
                Encoding.UTF8.GetBytes($"{options.Value.Email}:{token}")));
}
