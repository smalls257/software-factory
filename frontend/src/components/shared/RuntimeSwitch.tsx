import React from 'react';
import type { TerminalRuntimeMode } from '../../core/harnessTypes';
import './runtimeSwitch.css';

interface Props {
  mode: TerminalRuntimeMode;
  onChange: (next: TerminalRuntimeMode) => void;
  /** Accessible name for the group; the visible label is rendered by the caller. */
  label?: string;
}

/** One switch, one wording, everywhere the user picks where chat or a shell runs. */
export const RuntimeSwitch: React.FC<Props> = ({ mode, onChange, label = 'Run chat on' }) => (
  <div className="runtime-switch" role="group" aria-label={label}>
    <button type="button" aria-pressed={mode === 'container'} onClick={() => onChange('container')}>Container</button>
    <button type="button" aria-pressed={mode === 'local_cli'} onClick={() => onChange('local_cli')}>Local Host CLI</button>
  </div>
);
