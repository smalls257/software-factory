import React, { useEffect, useState } from 'react';
import { useFactory } from '../../state/useFactoryStore';
import { declaredImageNames } from './containerImages';
import { DeclaredImagesTable } from './DeclaredImagesTable';
import { RunningContainersTable } from './RunningContainersTable';

const SWEEP_CONFIRMATION = 'Stop all running sandbox containers? Work in progress inside them will be interrupted.';

const ConcurrencyCard: React.FC<{ currentCap: number; onSave: (cap: number) => Promise<unknown> }> = ({ currentCap, onSave }) => {
  const [capInput, setCapInput] = useState(String(currentCap));
  useEffect(() => { setCapInput(String(currentCap)); }, [currentCap]);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    const parsed = Number(capInput);
    if (Number.isFinite(parsed) && parsed >= 1) await onSave(parsed);
  };

  return (
    <div className="calm-card registry-card-row">
      <div>
        <strong className="registry-card-title">Sandbox Container Images &amp; Concurrency</strong>
        <div className="registry-hint">Local sandboxes pick an image per language stack; <span className="mono">ghcr.io</span> images use GitHub App authentication.</div>
      </div>
      <form className="registry-inline-form" onSubmit={(e) => void handleSave(e)}>
        <label className="field-label" htmlFor="container-cap-inp">Max Concurrent</label>
        <input id="container-cap-inp" className="input mono registry-cap-input" type="number" min={1} max={32} value={capInput} onChange={(e) => setCapInput(e.target.value)} />
        <button type="submit" className="btn btn-primary btn-sm">Update Cap</button>
      </form>
    </div>
  );
};

export const ContainerImagesPanel: React.FC = () => {
  const { state, actions } = useFactory();
  const currentCap = state.containerSettings?.max_concurrent_agent_containers ?? 4;
  const sweep = () => { if (window.confirm(SWEEP_CONFIRMATION)) void actions.harnessActions?.cleanupContainers(); };
  return (
    <div className="registry-stack">
      <ConcurrencyCard currentCap={currentCap} onSave={actions.updateContainerCap} />
      <DeclaredImagesTable images={declaredImageNames(state.agentDefinitions)} />
      <RunningContainersTable
        containers={state.agentContainers} busy={Boolean(state.loading.agentContainers)}
        onSweep={sweep} onStop={(name) => void actions.killAgentContainer(name)}
      />
    </div>
  );
};
