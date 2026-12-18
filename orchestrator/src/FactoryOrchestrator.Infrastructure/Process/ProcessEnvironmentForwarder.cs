using System.Diagnostics;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

public static class ProcessEnvironmentForwarder
{
    /// Copies one env var from the current process to psi, if set.
    public static void ForwardIfSet(ProcessStartInfo psi, string name)
    {
        var val = Environment.GetEnvironmentVariable(name);
        if (!string.IsNullOrEmpty(val))
            psi.EnvironmentVariables[name] = val;
    }

    /// Forwards the GitHub App identity (owner, App id, installation id) only. The private key
    /// is deliberately never forwarded: helpers do not mint GitHub tokens, and an exported key
    /// is readable from the process list and `docker inspect` (F-09).
    public static void ForwardGithubVars(ProcessStartInfo psi)
    {
        ForwardIfSet(psi, "GITHUB_OWNER");
        ForwardIfSet(psi, "GITHUB_APP_ID");
        ForwardIfSet(psi, "GITHUB_APP_INSTALLATION_ID");
    }
}
