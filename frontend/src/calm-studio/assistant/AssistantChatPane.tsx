import React from 'react';
import { RuntimeSwitch } from '../../components/shared/RuntimeSwitch';
import type { ConversationMessage } from '../../core/platformTypes';
import { AssistantComposer } from './AssistantComposer';
import { CLEAR_CHAT_HINT } from './assistantHints';

const COMPOSER_PLACEHOLDER = 'Ask about runs, errors, or loops…';

const ChatStream: React.FC<{ messages: ConversationMessage[] }> = ({ messages }) => (
  <div className="chat-stream">
    {messages.length === 0 && (
      <div className="chat-bubble">Hi, I can help with runs, failing steps, and loop drafts in the current workspace.</div>
    )}
    {messages.map((msg) => (
      <div key={msg.id} className={`chat-bubble${msg.role === 'user' ? ' user' : ''}`}>{msg.content}</div>
    ))}
  </div>
);

const RuntimeStrip: React.FC<{ useLocalCli: boolean; onChange: (useLocalCli: boolean) => void }> = ({ useLocalCli, onChange }) => (
  <div className="assistant-runtime">
    <span>Run chat on</span>
    <RuntimeSwitch mode={useLocalCli ? 'local_cli' : 'container'} onChange={(m) => onChange(m === 'local_cli')} />
  </div>
);

export interface AssistantChatPaneProps {
  messages: ConversationMessage[]; busy: boolean;
  useLocalCliForChat: boolean; onSetLocalCli: (useLocalCli: boolean) => void;
  onClear: () => void; onSend: (message: string) => Promise<void>;
}

export const AssistantChatPane: React.FC<AssistantChatPaneProps> = (props) => (
  <>
    <div className="assistant-toolbar">
      <button type="button" className="btn btn-sm" title={CLEAR_CHAT_HINT} onClick={props.onClear}>Clear chat</button>
    </div>
    <RuntimeStrip useLocalCli={props.useLocalCliForChat} onChange={props.onSetLocalCli} />
    <ChatStream messages={props.messages} />
    <AssistantComposer placeholder={COMPOSER_PLACEHOLDER} disabled={props.busy} onSend={props.onSend} />
  </>
);
