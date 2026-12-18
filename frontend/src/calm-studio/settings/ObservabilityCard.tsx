import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { LogFormat, LogLevel, ObservabilitySettings } from '../../core/registrySourceTypes';
import { useFactory } from '../../state/useFactoryStore';
import './settings.css';
import { SaveStatus } from './SaveStatus';
import { useSaveFlash } from './useSaveFlash';

const LOG_LEVEL_OPTIONS = ['DEBUG', 'INFO', 'WARNING', 'ERROR'].map((level) => ({ value: level, label: level }));
const LOG_FORMAT_OPTIONS = [{ value: 'json', label: 'json' }, { value: 'text', label: 'text' }];

const DEFAULT_OBSERVABILITY: ObservabilitySettings = {
  log_level: 'INFO', log_format: 'json', log_to_file: false, log_file_path: '/tmp/factory-worker.log',
  log_retention_days: 14, langfuse_enabled: false, langfuse_base_url: 'http://langfuse:3000',
  langfuse_public_key_secret: 'LANGFUSE_PUBLIC_KEY', langfuse_secret_key_secret: 'LANGFUSE_SECRET_KEY',
};

export const ObservabilityCard: React.FC = () => {
  const { state, actions } = useFactory();
  const saved = state.hubSurface?.observability ?? DEFAULT_OBSERVABILITY;
  const [draft, setDraft] = useState<ObservabilitySettings>(saved);
  const testRes = state.hubSurface?.langfuseTest ?? null;
  const { flash, run } = useSaveFlash();
  const dirty = JSON.stringify(draft) !== JSON.stringify(saved);

  useEffect(() => {
    if (state.hubSurface?.observability) setDraft(state.hubSurface.observability);
  }, [state.hubSurface?.observability]);

  const save = (e: React.FormEvent) => {
    e.preventDefault();
    void run(async () => (await actions.hubActions?.updateObservability(draft)) ?? false);
  };

  return (
    <form className="calm-card" onSubmit={save}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <h3 style={{ margin: 0, fontSize: 14.5 }}>Observability &amp; Langfuse Tracing<InfoTip about="Langfuse tracing" text="Controls how much the factory logs and whether it sends traces of each step to a Langfuse server, so you can see what happened during a run." /></h3>
        <button type="button" className="btn btn-sm" onClick={() => void actions.hubActions?.testLangfuse(draft.langfuse_base_url)}>Test Langfuse</button>
      </div>
      <div className="grid-2">
        <div className="field-group">
          <label className="field-label" htmlFor="obs-level">Log Level</label>
          <ChoiceSelect id="obs-level" label="Log Level" value={draft.log_level} options={LOG_LEVEL_OPTIONS} onChange={(value) => setDraft({ ...draft, log_level: value as LogLevel })} />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="obs-fmt">Log Format</label>
          <ChoiceSelect id="obs-fmt" label="Log Format" value={draft.log_format} options={LOG_FORMAT_OPTIONS} onChange={(value) => setDraft({ ...draft, log_format: value as LogFormat })} />
        </div>
      </div>
      <div className="field-group">
        <label className="field-label" htmlFor="obs-url">Langfuse Base URL</label>
        <input id="obs-url" className="input mono" value={draft.langfuse_base_url} onChange={(e) => setDraft({ ...draft, langfuse_base_url: e.target.value })} />
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5 }}>
          <input type="checkbox" checked={draft.langfuse_enabled} onChange={(e) => setDraft({ ...draft, langfuse_enabled: e.target.checked })} />
          <span>Enable Langfuse OTel spans</span>
        </label>
        <div className="settings-inline">
          {testRes && <span className={`pill ${testRes.ok ? 'pill--ok' : 'pill--danger'}`}>{testRes.ok ? 'Connected' : 'Unreachable'}</span>}
          <SaveStatus dirty={dirty} flash={flash} />
          <button type="submit" className="btn btn-primary btn-sm">Save Settings</button>
        </div>
      </div>
    </form>
  );
};
