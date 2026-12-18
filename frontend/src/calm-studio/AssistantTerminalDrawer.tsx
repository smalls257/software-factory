import React, { useEffect } from 'react';
import { useFactory } from '../state/useFactoryStore';
import './assistant/assistantDrawer.css';
import { AssistantChatPane } from './assistant/AssistantChatPane';
import { AssistantDrawerHead } from './assistant/AssistantDrawerHead';
import { AssistantTerminalTab } from './assistant/AssistantTerminalTab';
import { useCopilotThread } from './assistant/useCopilotThread';

function useAssistantSelection() {
  const { state } = useFactory();
  const project = state.projects.find((p) => p.id === state.selection.projectId) ?? state.projects[0] ?? null;
  const useLocalCli = Boolean(state.harness?.localRuntime?.useLocalCliForChat);
  return { project, useLocalCli };
}

function useToggleShortcut(isOpen: boolean, setOpen: (open: boolean) => void): void {
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!(e.metaKey || e.ctrlKey) || e.key.toLowerCase() !== 'j') return;
      e.preventDefault();
      setOpen(!isOpen);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, setOpen]);
}

const ChatTab: React.FC = () => {
  const { state, actions } = useFactory();
  const { project, useLocalCli } = useAssistantSelection();
  const copilot = useCopilotThread(project);
  return (
    <AssistantChatPane
      messages={copilot.messages}
      busy={Boolean(state.loading.helper)}
      useLocalCliForChat={useLocalCli}
      onSetLocalCli={(next) => void actions.harnessActions?.toggleLocalCliForChat?.(next)}
      onClear={copilot.clear}
      onSend={copilot.ask}
    />
  );
};

const TerminalTab: React.FC = () => {
  const { actions } = useFactory();
  const { project, useLocalCli } = useAssistantSelection();
  return (
    <AssistantTerminalTab
      projectId={project?.id ?? null} role="helper"
      runtimeMode={useLocalCli ? 'local_cli' : 'container'}
      onRuntimeModeChange={(m) => void actions.harnessActions?.toggleLocalCliForChat?.(m === 'local_cli')}
    />
  );
};

export const AssistantTerminalDrawer: React.FC = () => {
  const { state, actions } = useFactory();
  const surface = actions.studioActions?.setStudioSurface;
  const isOpen = state.studioSurface?.assistantOpen ?? false;
  const activeTab = state.studioSurface?.assistantTab ?? 'chat';

  useToggleShortcut(isOpen, (open) => surface?.({ assistantOpen: open }));

  if (!isOpen) return null;
  return (
    <aside className="assistant-drawer" aria-label="Assistant and terminal">
      <AssistantDrawerHead activeTab={activeTab} onSelectTab={(tab) => surface?.({ assistantTab: tab })} onClose={() => surface?.({ assistantOpen: false })} />
      {activeTab === 'chat' ? <ChatTab /> : <TerminalTab />}
    </aside>
  );
};
