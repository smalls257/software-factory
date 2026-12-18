import { useState } from 'react';
import type { Project } from '../../core/executionTypes';
import type { ConversationMessage } from '../../core/platformTypes';
import type { FactoryState } from '../../state/storeTypes';
import { useFactory } from '../../state/useFactoryStore';

function buildCopilotContextJson(state: FactoryState, activeProject: Project | null): string {
  return JSON.stringify({
    workspace: state.activeShell,
    projectId: activeProject?.id,
    runId: state.selection.runId,
    runError: state.selectedRun?.error ?? state.selectedRun?.failureReason,
    loopDraft: state.studioSurface?.loopDraft?.name,
  });
}

function copilotMessage(role: 'user' | 'assistant', content: string): ConversationMessage {
  return { id: `cp-${role === 'user' ? 'u' : 'a'}-${Date.now()}`, conversationId: 'copilot', role, content, createdAt: new Date().toISOString() };
}

// The copilot has no server-side conversation, so its thread lives only in this hook.
export function useCopilotThread(activeProject: Project | null) {
  const { state, actions } = useFactory();
  const [messages, setMessages] = useState<ConversationMessage[]>([]);

  const ask = async (message: string) => {
    setMessages((prev) => [...prev, copilotMessage('user', message)]);
    const reply = await actions.harnessActions?.askWorkbenchHelper(message, buildCopilotContextJson(state, activeProject));
    if (reply) setMessages((prev) => [...prev, copilotMessage('assistant', reply)]);
  };
  return { messages, ask, clear: () => setMessages([]) };
}
