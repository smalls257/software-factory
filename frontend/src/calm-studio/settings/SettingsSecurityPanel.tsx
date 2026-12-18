import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { DefaultEngines } from '../../core/engineChoice';
import type { SandboxMode } from '../../core/platformTypes';
import { useFactory } from '../../state/useFactoryStore';
import './settings.css';
import { EngineDefaultsFields } from './EngineDefaultsFields';
import { SaveStatus } from './SaveStatus';
import { useSaveFlash } from './useSaveFlash';

const SANDBOX_MODES: SandboxMode[] = ['Docker', 'Codespaces', 'Local'];
const SANDBOX_OPTIONS = SANDBOX_MODES.map((mode) => ({ value: mode, label: mode }));
const sameEngines = (a: DefaultEngines, b: DefaultEngines) => JSON.stringify(Object.entries(a).sort()) === JSON.stringify(Object.entries(b).sort());

const CloudFields: React.FC<{
  region: string; roleArn: string; onRegion: (v: string) => void; onRole: (v: string) => void;
}> = ({ region, roleArn, onRegion, onRole }) => (
  <>
    <div className="field-group" style={{ marginBottom: 0 }}>
      <label className="field-label" htmlFor="set-region">Default AWS Region</label>
      <input id="set-region" className="input mono" value={region} onChange={(e) => onRegion(e.target.value)} />
    </div>
    <div className="field-group" style={{ marginBottom: 0 }}>
      <label className="field-label" htmlFor="set-oidc">GitHub Actions OIDC IAM Role</label>
      <input id="set-oidc" className="input mono" value={roleArn} placeholder="arn:aws:iam::<account-id>:role/<deploy-role>" onChange={(e) => onRole(e.target.value)} />
    </div>
  </>
);

export const SettingsSecurityPanel: React.FC = () => {
  const { state, actions } = useFactory();
  const platform = state.harness?.platformSettings;
  const [sandboxMode, setSandboxMode] = useState<SandboxMode>(() => platform?.defaultSandboxMode ?? state.sandboxMode ?? 'Docker');
  const [defaultEngines, setDefaultEngines] = useState<DefaultEngines>(() => platform?.defaultEngines ?? {});
  const [cloudRegion, setCloudRegion] = useState(() => platform?.cloudRegion ?? '');
  const [oidcRoleArn, setOidcRoleArn] = useState(() => platform?.oidcRoleArn ?? '');
  const [cloudOpen, setCloudOpen] = useState(() => Boolean(platform?.oidcRoleArn));
  const { flash, run } = useSaveFlash();
  const dirty = Boolean(platform) && (sandboxMode !== platform?.defaultSandboxMode || cloudRegion !== platform?.cloudRegion || oidcRoleArn !== platform?.oidcRoleArn || !sameEngines(defaultEngines, platform?.defaultEngines ?? {}));

  useEffect(() => {
    if (!platform) return;
    setSandboxMode(platform.defaultSandboxMode);
    setDefaultEngines(platform.defaultEngines ?? {});
    setCloudRegion(platform.cloudRegion);
    setOidcRoleArn(platform.oidcRoleArn);
    if (platform.oidcRoleArn) setCloudOpen(true);
  }, [platform]);

  const handleSandboxChange = (next: SandboxMode) => {
    setSandboxMode(next);
    actions.switchSandboxMode(next);
  };

  const saveRuntimeDefaults = () => run(async () => {
    actions.switchSandboxMode(sandboxMode);
    return actions.harnessActions?.savePlatformSettings({
      writebackEnabled: platform?.writebackEnabled ?? true,
      defaultSandboxMode: sandboxMode,
      defaultEngines,
      engines: platform?.engines,
      cloudRegion: cloudRegion.trim(),
      oidcRoleArn: oidcRoleArn.trim(),
    }) ?? false;
  });

  return (
    <div className="calm-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 12 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: 14.5 }}>Sandbox Runtime Defaults &amp; Cloud Deploys</h3>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 4 }}>
            Repository and environment secrets stay natively inside GitHub Codespaces Secrets &amp; GitHub Actions.
          </div>
        </div>
        <div className="settings-inline">
          <SaveStatus dirty={dirty} flash={flash} />
          <button type="button" className="btn btn-primary btn-sm" onClick={() => void saveRuntimeDefaults()}>Save Runtime Defaults</button>
        </div>
      </div>
      <div className="grid-3">
        <div className="field-group" style={{ marginBottom: 0 }}>
          <label className="field-label" htmlFor="set-sandbox">Default Sandbox Mode</label><InfoTip about="default sandbox mode" text="Where a run's agents and checks execute unless the run says otherwise: Docker, Codespaces, or Local." />
          <ChoiceSelect id="set-sandbox" label="Default Sandbox Mode" value={sandboxMode} options={SANDBOX_OPTIONS} onChange={(value) => handleSandboxChange(value as SandboxMode)} />
        </div>
        <EngineDefaultsFields modes={SANDBOX_MODES} catalog={platform} value={defaultEngines} onChange={setDefaultEngines} />
        {cloudOpen && <CloudFields region={cloudRegion} roleArn={oidcRoleArn} onRegion={setCloudRegion} onRole={setOidcRoleArn} />}
      </div>
      <label className="settings-cloud-toggle" style={{ marginTop: 12 }}>
        <input type="checkbox" checked={cloudOpen} onChange={(e) => setCloudOpen(e.target.checked)} />
        <span>Deploy to AWS from GitHub Actions (shows region and IAM role)</span>
      </label>
    </div>
  );
};
