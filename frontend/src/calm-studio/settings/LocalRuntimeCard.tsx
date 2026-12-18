import React, { useEffect } from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import type { LocalRuntimeStatus } from '../../core/harnessTypes';
import { useFactory } from '../../state/useFactoryStore';
import './settings.css';
import { RuntimeSwitch } from '../../components/shared/RuntimeSwitch';

function resolveLocalBridgePill(runtime: LocalRuntimeStatus | null | undefined): { label: string; className: string } {
  if (!runtime || !runtime.bridgeReachable) {
    return { label: 'Bridge Offline (run ./scripts/studio-up.sh)', className: 'pill pill--warn' };
  }
  if (!runtime.cliInstalled) {
    return { label: 'Bridge Online · CLI Missing', className: 'pill pill--warn' };
  }
  const suffix = runtime.version ? ` · ${runtime.version}` : '';
  return { label: `Connected${suffix}`, className: 'pill pill--ok' };
}

export const LocalRuntimeCard: React.FC = () => {
  const { state, actions } = useFactory();
  const runtime = state.harness?.localRuntime ?? null;
  const useLocalCliForChat = Boolean(runtime?.useLocalCliForChat);
  const pill = resolveLocalBridgePill(runtime);

  useEffect(() => {
    if (!runtime) void actions.harnessActions?.refreshLocalRuntimeStatus?.();
  }, []);

  return (
    <div className="calm-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12, gap: 8 }}>
        <h3 style={{ margin: 0, fontSize: 14.5 }}>Local Host CLI &amp; Codespace SSO Bridge<InfoTip about="the local host bridge" text="Lets chat and agents use the command-line tools signed in on your own workstation instead of API keys stored in the browser." /></h3>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() => void actions.harnessActions?.refreshLocalRuntimeStatus?.()}
        >
          Check Host CLI
        </button>
      </div>

      <div className="field-group">
        <span className="field-label">Host Bridge &amp; CLI Status</span>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span className={pill.className}>{pill.label}</span>
          {runtime?.bridgeUrl && (
            <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>
              {runtime.bridgeUrl}
            </span>
          )}
        </div>
      </div>

      <div className="field-group" style={{ marginBottom: 0 }}>
        <span className="field-label">Run chat on</span>
        <div className="settings-inline">
          <RuntimeSwitch mode={useLocalCliForChat ? 'local_cli' : 'container'} onChange={(m) => void actions.harnessActions?.toggleLocalCliForChat?.(m === 'local_cli')} />
          <span style={{ fontSize: 12, color: 'var(--muted)' }}>
            Local Host CLI uses your workstation's enterprise SSO login without storing browser API keys. This choice applies to Studio chat, the Assistant and the Terminal.
          </span>
        </div>
      </div>
    </div>
  );
};
