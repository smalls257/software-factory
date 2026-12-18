import React from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import { engineChoiceOptions, sandboxModeKey, type DefaultEngines, type EngineSettings } from '../../core/engineChoice';
import type { SandboxMode } from '../../core/platformTypes';

interface Props {
  modes: SandboxMode[];
  catalog: EngineSettings | null | undefined;
  value: DefaultEngines;
  onChange: (next: DefaultEngines) => void;
}

/** One engine selector per sandbox mode: the platform level of the engine precedence, edited as settings data. */
export const EngineDefaultsFields: React.FC<Props> = ({ modes, catalog, value, onChange }) => (
  <>
    {modes.map((mode) => {
      const key = sandboxModeKey(mode);
      return (
        <div key={key} className="field-group" style={{ marginBottom: 0 }}>
          <label className="field-label" htmlFor={`set-engine-${key}`}>Default Engine: {mode}</label>
          <InfoTip about={`default engine for ${mode}`} text={`The engine that runs a ${mode} run's agents when neither the run nor its project names one.`} />
          <ChoiceSelect
            id={`set-engine-${key}`} label={`Default Engine: ${mode}`} value={value[key] ?? ''}
            options={engineChoiceOptions(catalog)} onChange={(engine) => onChange({ ...value, [key]: engine })}
          />
        </div>
      );
    })}
  </>
);
