import React, { useLayoutEffect, useRef, useState } from 'react';

interface AssistantComposerProps {
  placeholder: string; disabled: boolean; onSend: (message: string) => Promise<void>;
}

// Enter sends and Shift+Enter inserts a newline, matching chat tools; IME composition must not send.
function isSendKey(e: React.KeyboardEvent<HTMLTextAreaElement>): boolean {
  return e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing;
}

export const AssistantComposer: React.FC<AssistantComposerProps> = ({ placeholder, disabled, onSend }) => {
  const [draft, setDraft] = useState('');
  const boxRef = useRef<HTMLTextAreaElement | null>(null);

  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box) return;
    box.style.height = 'auto';
    box.style.height = `${box.scrollHeight}px`;
  }, [draft]);

  const send = async () => {
    const message = draft.trim();
    if (!message || disabled) return;
    setDraft('');
    await onSend(message);
  };

  return (
    <form className="chat-compose" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <textarea
        ref={boxRef} className="input assistant-composer__box" aria-label="Message assistant" rows={1}
        value={draft} placeholder={placeholder} disabled={disabled}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => { if (isSendKey(e)) { e.preventDefault(); void send(); } }}
      />
      <button type="submit" className="btn btn-primary btn-sm" disabled={disabled || !draft.trim()}>Send</button>
    </form>
  );
};
