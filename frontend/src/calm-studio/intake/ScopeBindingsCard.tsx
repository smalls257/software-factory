import React, { useState } from 'react';
import { LoopBindingSelect } from '../../components/shared/LoopBindingSelect';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import { BUILTIN_SLOTS, STACK_CHOICES } from './scopeSlots';
import type { ScopeDraft } from './useScopeDraft';

interface Props {
  draft: ScopeDraft; publishedVersions: Record<string, number[]>; workflowFiles: string[]; detectedStack: string | null;
  engineOptions: { value: string; label: string }[];
  disabled: boolean; onChange: (next: Partial<ScopeDraft>) => void; onSave: () => void;
}

/** A stored value missing from the offered choices stays selectable so saving never drops it. */
const withCurrent = (choices: readonly string[], current: string) =>
  current && !choices.includes(current) ? [current, ...choices] : [...choices];

const unsetOption = (label: string) => ({ value: '', label });
const plainOption = (value: string) => ({ value, label: value });

function workflowOptions(workflowFiles: string[], current: string) {
  const unsetLabel = workflowFiles.length ? 'Not set: choose a workflow' : 'Not set (no workflows found in the repo)';
  const files = withCurrent(workflowFiles, current).map((w) => ({ value: w, label: workflowFiles.includes(w) ? w : `${w} (not found in repo)` }));
  return [unsetOption(unsetLabel), ...files];
}

const CustomSlotsEditor: React.FC<{ slots: Record<string, string>; onChange: (next: Record<string, string>) => void }> = ({ slots, onChange }) => {
  const [key, setKey] = useState('');
  const [val, setVal] = useState('');
  const add = () => {
    const cleanKey = key.trim().replace(/^\$\{|\}$/g, '');
    if (!cleanKey || BUILTIN_SLOTS.has(cleanKey)) return;
    onChange({ ...slots, [cleanKey]: val });
    setKey(''); setVal('');
  };
  const remove = (slotKey: string) => { const next = { ...slots }; delete next[slotKey]; onChange(next); };
  return (
    <>
      {Object.entries(slots).map(([slotKey, slotVal]) => (
        <div key={slotKey} className="intake-slot-row">
          <span className="pill mono">${`{${slotKey}}`}</span>
          <input className="input mono" aria-label={`Slot value ${slotKey}`} value={slotVal} onChange={(e) => onChange({ ...slots, [slotKey]: e.target.value })} />
          <button type="button" className="btn btn-danger btn-sm" aria-label={`Remove slot ${slotKey}`} onClick={() => remove(slotKey)}>×</button>
        </div>
      ))}
      <div className="intake-slot-row">
        <input className="input mono" aria-label="Custom slot key" placeholder="custom_slot_key" value={key} onChange={(e) => setKey(e.target.value)} />
        <input className="input mono" aria-label="Custom slot value" placeholder="slot value" value={val} onChange={(e) => setVal(e.target.value)} />
        <button type="button" className="btn btn-sm" disabled={!key.trim()} onClick={add}>+ Slot</button>
      </div>
    </>
  );
};

export const ScopeBindingsCard: React.FC<Props> = ({ draft, publishedVersions, workflowFiles, detectedStack, engineOptions, disabled, onChange, onSave }) => (
  <div className="calm-card">
    <div className="intake-card-head"><h3 className="intake-h3">Per-Project Loop &amp; Slot Overrides<InfoTip about="slot overrides" text="A slot is a named value a loop takes, written like ${stack}. Values set here replace the loop defaults for runs in this project." /></h3></div>
    <div className="grid-2">
      <div className="field-group"><label className="field-label" htmlFor="ps-loop">Default Delivery Loop</label><LoopBindingSelect id="ps-loop" label="Default Delivery Loop" value={draft.defaultLoop} publishedVersions={publishedVersions} disabled={disabled} onChange={(defaultLoop) => onChange({ defaultLoop })} /></div>
      <div className="field-group"><label className="field-label" htmlFor="ps-jira">Jira Project Key (optional)</label><input id="ps-jira" className="input mono" value={draft.jiraKey} onChange={(e) => onChange({ jiraKey: e.target.value })} placeholder="PAY" /></div>
    </div>
    <div className="field-group">
      <label className="field-label" htmlFor="ps-engine">Default Engine<InfoTip about="default engine" text="The engine that runs every agent in this project's runs, unless a run names another. With none set, the platform default for the run's sandbox mode applies." /></label>
      <ChoiceSelect id="ps-engine" label="Default Engine" value={draft.defaultEngine} options={[unsetOption('Platform default'), ...withCurrent(engineOptions.map((o) => o.value), draft.defaultEngine).map((v) => engineOptions.find((o) => o.value === v) ?? plainOption(v))]} onChange={(defaultEngine) => onChange({ defaultEngine })} />
    </div>
    <div className="grid-2">
      <div className="field-group">
        <label className="field-label" htmlFor="ps-stack">${'{stack}'}</label>
        <ChoiceSelect id="ps-stack" className="mono" label="${stack}" value={draft.stack} options={[unsetOption('Not set: choose a stack'), ...withCurrent(STACK_CHOICES, draft.stack).map(plainOption)]} onChange={(stack) => onChange({ stack })} />
        {!draft.stack && detectedStack && <button type="button" className="btn btn-sm intake-hint" onClick={() => onChange({ stack: detectedStack })}>Use {detectedStack} (from the attached repo)</button>}
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="ps-wf">${'{deploy_workflow}'}</label>
        <ChoiceSelect id="ps-wf" className="mono" label="${deploy_workflow}" value={draft.workflow} options={workflowOptions(workflowFiles, draft.workflow)} onChange={(workflow) => onChange({ workflow })} />
      </div>
    </div>
    <div className="field-group"><label className="field-label" htmlFor="ps-url">${'{prod_health_url}'}</label><input id="ps-url" className="input mono" value={draft.healthUrl} placeholder="Not set" onChange={(e) => onChange({ healthUrl: e.target.value })} /></div>
    <CustomSlotsEditor slots={draft.extraSlots} onChange={(extraSlots) => onChange({ extraSlots })} />
    <button type="button" className="btn btn-primary btn-sm" disabled={disabled} onClick={onSave}>Save Project Bindings</button>
  </div>
);
