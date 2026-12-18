import React, { useState } from 'react';
import { applySandboxBindings, isSandboxEditable, sandboxChoiceFrom } from '../../core/triggerSandbox';
import type { Trigger } from '../../core/triggerTypes';
import { TriggerSandboxFields } from './TriggerSandboxFields';

export const TriggerSandboxEditor: React.FC<{ trigger: Trigger; onSave: (bindings: Trigger['bindings']) => Promise<boolean> }> = ({ trigger, onSave }) => {
  const [choice, setChoice] = useState(() => sandboxChoiceFrom(trigger.bindings));
  if (!isSandboxEditable(trigger.bindings)) return <ReadOnlyNote name={trigger.name} />;
  return (
    <div className="intake-toolbar" aria-label={`Sandbox ${trigger.name}`}>
      <TriggerSandboxFields choice={choice} onChange={setChoice} label={`Sandbox mode of ${trigger.name}`} />
      <button type="button" className="btn btn-primary btn-sm" onClick={() => void onSave(applySandboxBindings(trigger.bindings, choice))}>Save Sandbox</button>
    </div>
  );
};

const ReadOnlyNote: React.FC<{ name: string }> = ({ name }) => (
  <div className="intake-toolbar" aria-label={`Sandbox ${name}`}>
    <span style={{ fontSize: 12.5, color: 'var(--muted)' }}>Sandbox mode comes from the event; edit it through the API.</span>
  </div>
);
