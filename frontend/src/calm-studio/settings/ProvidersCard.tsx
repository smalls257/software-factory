import React, { useState } from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import type { ProviderAuthStatus } from '../../core/harnessTypes';
import type { Provider } from '../../core/platformTypes';
import { useFactory } from '../../state/useFactoryStore';
import './settings.css';
import { ProviderActions } from './ProviderActions';
import { findDuplicateUrlPeers } from './providerUrls';

const ProviderRow: React.FC<{
  p: Provider; auth?: ProviderAuthStatus; duplicatePeers: string[];
  onVerify: (id: string) => void; onRefresh: (id: string) => void; onDelete: (id: string) => void;
}> = ({ p, auth, duplicatePeers, onVerify, onRefresh, onDelete }) => {
  const isAmbientSso = p.env_vars?.FACTORY_AUTH_MODE === 'ambient_sso';
  const authReady = Boolean(auth?.bridge_reachable && auth?.cli_installed);
  const isDuplicate = duplicatePeers.length > 0;
  return (
    <div className="step-row">
      <div>
        <strong>{p.display_name}</strong> <span className="pill mono">{p.id}</span>
        {p.is_default && <span className="pill pill--ok" style={{ marginLeft: 6 }}>default</span>}
        {isAmbientSso && <span className="pill pill--ok" style={{ marginLeft: 6 }}>Ambient SSO (No API Key)</span>}
        {auth && <span className={`pill ${authReady ? 'pill--ok' : 'pill--warn'}`} style={{ marginLeft: 6 }}>{authReady ? 'Auth Verified' : 'Bridge Offline'}</span>}
        <div className={`mono settings-provider-url${isDuplicate ? ' is-duplicate' : ''}`}>
          {p.base_url || 'managed endpoint'} · {p.available_models.length} model(s)
        </div>
        {p.secret_refs?.map((r) => <div key={r.env_key} className="mono settings-provider-url">{r.env_key} ← {r.name}</div>)}
        {isDuplicate && <span className="pill pill--warn" role="note">Same base URL as {duplicatePeers.join(', ')}: check for a duplicate entry</span>}
      </div>
      <ProviderActions name={p.display_name} canDelete={!p.is_default}
        onVerify={() => onVerify(p.id)} onRefresh={() => onRefresh(p.id)} onDelete={() => onDelete(p.id)} />
    </div>
  );
};

export const ProvidersCard: React.FC = () => {
  const { state, actions } = useFactory();
  const [provId, setProvId] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const peers = findDuplicateUrlPeers(state.providers);

  const addProvider = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!provId.trim() || !displayName.trim()) return;
    const ok = await actions.upsertProvider(provId.trim(), {
      display_name: displayName.trim(), agent_provider: provId.trim(), base_url: baseUrl.trim() || null, is_active: true,
    });
    if (ok) { setProvId(''); setDisplayName(''); setBaseUrl(''); }
  };

  return (
    <div className="calm-card">
      <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
        <h3 style={{ margin: 0, fontSize: 14.5 }}>Model providers</h3>
        <InfoTip about="model providers" text="The services that host the models agents call. Each agent picks a provider and one of its models." />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginBottom: 12 }}>
        {state.providers.length === 0 && <div style={{ fontSize: 12.5, color: 'var(--muted)' }}>No model providers registered yet.</div>}
        {state.providers.map((p) => (
          <ProviderRow key={p.id} p={p} auth={state.harness?.providerAuth?.[p.id]} duplicatePeers={peers.get(p.id) ?? []}
            onVerify={(id) => void actions.harnessActions?.checkProviderAuth?.(id)}
            onRefresh={(id) => void actions.refreshProviderModels(id)}
            onDelete={(id) => void actions.deleteProvider(id)} />
        ))}
      </div>
      <form className="grid-3" style={{ alignItems: 'end' }} onSubmit={(e) => void addProvider(e)}>
        <div><label className="field-label" htmlFor="pr-id">Provider ID</label><input id="pr-id" className="input mono" value={provId} onChange={(e) => setProvId(e.target.value)} placeholder="local-inference" required /></div>
        <div><label className="field-label" htmlFor="pr-name">Display Name</label><input id="pr-name" className="input" value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Local Inference Host" required /></div>
        <div style={{ display: 'flex', gap: 6 }}>
          <div style={{ flex: 1 }}><label className="field-label" htmlFor="pr-url">Base URL</label><input id="pr-url" className="input mono" value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="http://host:8081/v1" /></div>
          <button type="submit" className="btn btn-primary" style={{ alignSelf: 'end' }}>Save</button>
        </div>
      </form>
    </div>
  );
};
