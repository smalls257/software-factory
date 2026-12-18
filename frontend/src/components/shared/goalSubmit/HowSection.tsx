import React from 'react';
import { ChoiceSelect } from '../ChoiceSelect';
import { InfoTip } from '../InfoTip';
import type { SandboxMode } from '../../../core/platformTypes';
import { SANDBOX_MODE_OPTIONS, canKeepSandbox } from '../../../core/engineChoice';
import { STARTER_LOOPS } from '../../../core/starterLibrary';
import { KeepSandboxField } from '../KeepSandboxField';
import { Combobox } from './Combobox';

interface HowSectionProps {
  loopRef: string;
  loopOptions: string[];
  sandboxMode: SandboxMode;
  engine: string;
  engineOptions: { value: string; label: string }[];
  paramsJson: string;
  keepSandboxOnFailure: boolean;
  onChangeLoopRef: (ref: string) => void;
  onChangeSandboxMode: (mode: SandboxMode) => void;
  onChangeEngine: (engine: string) => void;
  onChangeParamsJson: (json: string) => void;
  onChangeKeepSandboxOnFailure: (keep: boolean) => void;
}

export const HowSection: React.FC<HowSectionProps> = (p) => (
  <section className="fc-modal__section" aria-label="How to run">
    <h4>How to run<InfoTip about="how to run" text="Pick the loop to run, the sandbox mode (where its agents execute: Docker, Codespaces or the worker machine), the engine that runs every agent in the run, and any input values the loop takes as loop params, written as JSON." /></h4>
    <div className="fc-modal__grid">
      <Combobox
        label="Loop" value={p.loopRef} onChange={p.onChangeLoopRef}
        options={p.loopOptions.map((r) => ({ value: r, label: r }))} placeholder={STARTER_LOOPS.deliverFeature}
      />
      <div>
        <label className="fc-field">
          <span>Sandbox Mode</span>
          <ChoiceSelect label="Sandbox Mode" value={p.sandboxMode} options={SANDBOX_MODE_OPTIONS} onChange={(value) => p.onChangeSandboxMode(value as SandboxMode)} />
        </label>
      </div>
      <label className="fc-field">
        <span>Engine</span>
        <ChoiceSelect label="Engine" value={p.engine} options={p.engineOptions} disabled={p.engineOptions.length === 0} onChange={p.onChangeEngine} />
      </label>
    </div>
    {canKeepSandbox(p.sandboxMode) && <KeepSandboxField checked={p.keepSandboxOnFailure} onChange={p.onChangeKeepSandboxOnFailure} />}
    <label className="fc-field">
      <span>Loop Params (JSON)</span>
      <textarea rows={3} autoComplete="off" spellCheck={false} value={p.paramsJson} onChange={(e) => p.onChangeParamsJson(e.target.value)} />
    </label>
  </section>
);
