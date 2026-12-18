using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;

namespace FactoryOrchestrator.Tests.Unit.Infrastructure;

// Security-review finding: the generated models.json carries provider.EnvVars["OPENAI_API_KEY"]
// in plaintext. Under the default umask, Directory.CreateDirectory/File.WriteAllText leave a
// 0755 dir and a 0644 file in shared temp space -- world-readable. These tests lock owner-only
// permissions on both, on the platforms where POSIX permission bits apply.
public class ModelsJsonStagingWriterTests
{
    private static AgentRoleConfig BuildRoleConfigWithProvider()
    {
        var provider = new ProviderConfig(
            Id: "local-llama",
            AgentProvider: "openai",
            EnvVars: new Dictionary<string, string>
            {
                ["PI_PROVIDER"] = "local",
                ["PI_BASE_URL"] = "http://localhost:8089",
                ["OPENAI_API_KEY"] = "local",
            },
            AvailableModels: [new ProviderModelInfo("qwen3.6-35b-a3b", 262144)]);
        return new AgentRoleConfig(
            "architect", "Architect", "system prompt", [], "qwen3.6-35b-a3b",
            16384, 180, true, new Dictionary<string, bool>(), provider);
    }

    [Fact]
    public void Write_GeneratedFileAndDirectory_AreOwnerOnly()
    {
        if (OperatingSystem.IsWindows())
            return; // No POSIX permission bits to assert on Windows -- see RestrictToOwner.

        var staged = ModelsJsonStagingWriter.Write(BuildRoleConfigWithProvider());
        Assert.NotNull(staged);
        var (hostPath, stagingDir) = staged!.Value;

        try
        {
            var fileMode = File.GetUnixFileMode(hostPath);
            Assert.Equal(UnixFileMode.UserRead | UnixFileMode.UserWrite, fileMode);

            var dirMode = File.GetUnixFileMode(stagingDir);
            Assert.Equal(UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute, dirMode);
        }
        finally
        {
            Directory.Delete(stagingDir, recursive: true);
        }
    }

    [Fact]
    public void Write_NoProviderConfigured_ReturnsNull()
    {
        var roleConfig = new AgentRoleConfig(
            "architect", "Architect", "system prompt", [], "",
            16384, 180, true, new Dictionary<string, bool>(), Provider: null);

        Assert.Null(ModelsJsonStagingWriter.Write(roleConfig));
    }
}
