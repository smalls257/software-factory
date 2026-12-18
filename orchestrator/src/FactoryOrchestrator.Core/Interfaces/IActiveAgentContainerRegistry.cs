namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Tracks which agent container names have a live owner in THIS process. Two independent
/// launch paths claim into the same registry: <c>TerminalController</c> for interactive PTY
/// WebSocket sessions, and <c>ProcessPiLauncher</c> (behind <c>PiSessionPool</c> /
/// <c>ConversationProcessManager</c>) for Copilot conversation
/// containers. Each claims its container when it starts owning it and releases in a
/// <c>finally</c> so an abnormal exit can never leave a phantom claim.
/// <c>AgentContainerStalenessSweeper</c> consults it so it never kills a container either
/// path still owns.
///
/// This registry is in-memory only. An orchestrator restart clears it -- which is correct:
/// after a restart, nothing in this process can ever reattach to a pre-restart container, so
/// every factory.agent=true container becomes eligible for reclaim once past the grace period.
/// </summary>
public interface IActiveAgentContainerRegistry
{
    void Claim(string containerName);
    void Release(string containerName);
    bool IsLive(string containerName);
}
