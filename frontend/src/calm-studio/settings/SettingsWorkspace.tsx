import React from 'react';
import { GitHubSettingsCard } from './GitHubSettingsCard';
import { LocalRuntimeCard } from './LocalRuntimeCard';
import { ObservabilityCard } from './ObservabilityCard';
import { ProvidersCard } from './ProvidersCard';
import { SettingsSecurityPanel } from './SettingsSecurityPanel';
import { WorkerSecretsCard } from './WorkerSecretsCard';

export const SettingsWorkspace: React.FC = () => (
  <div className="container-calm" style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
    <div className="grid-2">
      <GitHubSettingsCard />
      <ObservabilityCard />
    </div>
    <LocalRuntimeCard />
    <ProvidersCard />
    <WorkerSecretsCard />
    <SettingsSecurityPanel />
  </div>
);
