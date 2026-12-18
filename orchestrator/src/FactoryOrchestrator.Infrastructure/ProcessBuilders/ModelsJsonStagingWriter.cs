using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Stages a per-invocation, DB-generated models.json in a fresh temp directory for both PI
/// launch paths (TerminalSessionFactory's PTY path and ProcessPiLauncher's one-shot path).
/// Single implementation so the file-handling half (permissions, layout) can't drift between
/// the two the way the JSON-content half already didn't, thanks to PiModelsJsonBuilder.
///
/// The file carries provider.EnvVars["OPENAI_API_KEY"] in plaintext. Under the default umask
/// a directory created with Directory.CreateDirectory is 0755 and the file is 0644 -- world
/// readable on a shared host. Today's local-llama key is the literal string "local", but this
/// code is provider-generic, so the moment a real cloud key lands in provider.EnvVars this
/// becomes a genuine credential leak. Both the directory and the file are restricted to the
/// owner only.
/// </summary>
public static class ModelsJsonStagingWriter
{
    private const UnixFileMode OwnerOnlyDirectoryMode =
        UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute;
    private const UnixFileMode OwnerOnlyFileMode =
        UnixFileMode.UserRead | UnixFileMode.UserWrite;

    /// <summary>Returns the staged (hostPath, stagingDir) pair, or null when there is nothing
    /// to write -- no provider configured for the role (a legitimate DB state, not an error;
    /// see PiModelsJsonBuilder.Build).</summary>
    public static (string HostPath, string StagingDir)? Write(AgentRoleConfig? roleConfig)
    {
        var providerKey = AgentProviderResolver.ResolvePiProvider(roleConfig);
        var modelsJson = PiModelsJsonBuilder.Build(roleConfig, providerKey);
        if (modelsJson is null) return null;

        var stagingDir = CreateOwnerOnlyStagingDir();
        var hostModelsJson = System.IO.Path.Combine(stagingDir, "models.json");
        System.IO.File.WriteAllText(hostModelsJson, modelsJson);
        RestrictToOwner(hostModelsJson);
        return (hostModelsJson, stagingDir);
    }

    private static string CreateOwnerOnlyStagingDir()
    {
        var stagingDir = System.IO.Path.Combine(System.IO.Path.GetTempPath(), $"pi-models-{Guid.NewGuid():N}");

        // UnixFileMode overloads throw PlatformNotSupportedException on Windows -- there is no
        // POSIX permission bit to set there, so fall back to the plain create.
        if (OperatingSystem.IsWindows())
            System.IO.Directory.CreateDirectory(stagingDir);
        else
            System.IO.Directory.CreateDirectory(stagingDir, OwnerOnlyDirectoryMode);

        return stagingDir;
    }

    private static void RestrictToOwner(string filePath)
    {
        if (OperatingSystem.IsWindows()) return;
        System.IO.File.SetUnixFileMode(filePath, OwnerOnlyFileMode);
    }
}
