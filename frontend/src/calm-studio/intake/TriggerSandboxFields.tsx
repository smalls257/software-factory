import React from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { KeepSandboxField } from '../../components/shared/KeepSandboxField';
import { SANDBOX_MODE_OPTIONS, canKeepSandbox } from '../../core/engineChoice';
import type { SandboxMode } from '../../core/platformTypes';
import type { TriggerSandboxChoice } from '../../core/triggerSandbox';

const PROJECT_DEFAULT = 'project-default';
const OPTIONS = [{ value: PROJECT_DEFAULT, label: 'Use the project default' }, ...SANDBOX_MODE_OPTIONS];

export const TriggerSandboxFields: React.FC<{ choice: TriggerSandboxChoice; onChange: (choice: TriggerSandboxChoice) => void; label?: string }> = ({ choice, onChange, label = 'Sandbox mode' }) => (
  <>
    <div className="field-group">
      <label className="field-label">{label}</label>
      <ChoiceSelect label={label} value={choice.mode ?? PROJECT_DEFAULT} options={OPTIONS}
        onChange={(value) => onChange({ ...choice, mode: value === PROJECT_DEFAULT ? null : value as SandboxMode })} />
    </div>
    {choice.mode && canKeepSandbox(choice.mode) && (
      <KeepSandboxField checked={choice.keep} onChange={(keep) => onChange({ ...choice, keep })} />
    )}
  </>
);
