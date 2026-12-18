namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

public interface IMcpConfigGenerator
{
    string BuildForConversation(string role, string orchestratorUrl, bool useDocker);
    string BuildForTerminal(string role, string orchestratorUrl, bool useDocker);
}
