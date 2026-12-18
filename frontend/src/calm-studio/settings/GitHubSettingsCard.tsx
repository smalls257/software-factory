import React, { useEffect } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { Loop } from '../../core/catalogTypes';
import type { GitHubAuthSettings } from '../../core/harnessTypes';
import type { GitHubStatus } from '../../core/registrySourceTypes';
import { useFactory } from '../../state/useFactoryStore';
import { STARTER_LOOPS, starterLoopName } from '../../core/starterLibrary';
import './settings.css';
import { SaveStatus } from './SaveStatus';
import { useSaveFlash } from './useSaveFlash';

function buildLoopTemplates(loops: Loop[], defaultLoopTemplate: string | null): string[] {
  return Array.from(new Set([
    starterLoopName(STARTER_LOOPS.deliverFeature), starterLoopName(STARTER_LOOPS.buildFeature), starterLoopName(STARTER_LOOPS.runGithubDeploy), starterLoopName(STARTER_LOOPS.watchHealth),
    ...loops.map((l) => l.name),
    ...(defaultLoopTemplate ? [defaultLoopTemplate] : []),
  ]));
}

const GitHubReadinessPills: React.FC<{
  githubAuth: GitHubAuthSettings | null;
  gh: GitHubStatus | null;
}> = ({ githubAuth, gh }) => {
  const showPatLogin = Boolean(gh?.login && (gh.mode === 'pat' || githubAuth?.activeMode === 'pat'));
  if (!githubAuth && !showPatLogin) return null;
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 6 }}>
      {githubAuth?.hasAppCredentials && <span className="pill pill--ok">App Key Ready</span>}
      {githubAuth?.hasEnvPat && <span className="pill pill--ok">Env Token Ready</span>}
      {showPatLogin && <span className="pill pill--ok mono">@{gh?.login}</span>}
    </div>
  );
};

export const GitHubSettingsCard: React.FC = () => {
  const { state, actions } = useFactory();
  const gh = state.hubSurface?.githubStatus ?? null;
  const githubAuth = state.harness?.githubAuth ?? null;
  const platform = state.harness?.platformSettings ?? null;
  const writebackOn = platform?.writebackEnabled ?? true;
  const { flash, run } = useSaveFlash();
  const loopTemplates = buildLoopTemplates(state.loops, state.defaultLoopTemplate);

  useEffect(() => {
    if (!state.harness?.platformSettings) void actions.harnessActions?.refreshPlatformSettings?.();
    if (!state.harness?.githubAuth) void actions.harnessActions?.refreshGitHubAuthSettings?.();
  }, []);

  const handleRefreshStatus = () => {
    void actions.hubActions?.refreshGitHubStatus();
    void actions.harnessActions?.refreshGitHubAuthSettings?.();
  };

  const handleToggleWriteback = () => platform && run(() => actions.harnessActions?.savePlatformSettings({ ...platform, writebackEnabled: !writebackOn }) ?? Promise.resolve(false));

  return (
    <div className="calm-card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
        <h3 style={{ margin: 0, fontSize: 14.5 }}>GitHub &amp; Tracker Writeback</h3>
        <div className="settings-inline">
          <SaveStatus dirty={false} flash={flash} />
          <button type="button" className="btn btn-sm" onClick={handleRefreshStatus}>Refresh Status</button>
        </div>
      </div>
      <div className="field-group">
        <span className="field-label">Authentication Status</span>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span className={`pill ${gh?.connected ? 'pill--ok' : 'pill--warn'}`}>
            {gh ? `${gh.mode} · ${gh.connected ? 'connected' : 'disconnected'}` : 'checking…'}
          </span>
          {gh?.repo_count != null && <span className="mono">{gh.repo_count} accessible repos</span>}
        </div>
      </div>
      <div className="field-group">
        <GitHubReadinessPills githubAuth={githubAuth} gh={gh} />
        <div style={{ fontSize: 12.5, color: 'var(--muted)', marginTop: 6 }}>
          GitHub credentials are set on the worker, not here: the orchestrator reads its token from its environment, and each worker mints its own.
        </div>
      </div>
      <div className="field-group">
        <span className="field-label">Auto-Comment &amp; Link PRs to GitHub / Jira Tickets<InfoTip about="ticket writeback" text="When on, the factory comments on the originating ticket and links the pull request it opened." /></span>
        <button type="button" className={`btn btn-sm${writebackOn ? ' btn-ok' : ''}`} disabled={!platform}
          onClick={() => void handleToggleWriteback()}>
          {writebackOn ? 'Enabled (Comment + Link PR)' : 'Disabled'}
        </button>
      </div>
      <div className="field-group" style={{ marginBottom: 0 }}>
        <label className="field-label" htmlFor="set-default-loop">Default Loop Template</label><InfoTip about="Default Loop Template" text="The loop used for new work when a project has not chosen its own default." />
        <ChoiceSelect id="set-default-loop" className="mono" label="Default Loop Template" value={state.defaultLoopTemplate ?? ''}
          options={[{ value: '', label: 'None (use project default)' }, ...loopTemplates.map((name) => ({ value: name, label: name }))]}
          onChange={(value) => void actions.setDefaultLoopTemplate(value || null)} />
      </div>
    </div>
  );
};
