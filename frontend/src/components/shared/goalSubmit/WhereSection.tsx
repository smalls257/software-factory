import React from 'react';
import { ChoiceSelect } from '../ChoiceSelect';
import { InfoTip } from '../InfoTip';
import type { Project } from '../../../core/executionTypes';
import { Combobox } from './Combobox';

interface WhereSectionProps {
  projects: Project[];
  project: Project | null;
  repo: string;
  repoChoices: string[];
  observerMode: boolean;
  onChangeProject: (id: string) => void;
  onChangeRepo: (repo: string) => void;
  onChangeObserverMode: (on: boolean) => void;
}

export const WhereSection: React.FC<WhereSectionProps> = (p) => (
  <section className="fc-modal__section" aria-label="Where">
    <h4>Where<InfoTip about="where" text="The project and repository the work happens in. An observer run is read-only and needs no repository; it is for watching production rather than changing code." /></h4>
    <div className="fc-modal__grid">
      {p.projects.length >= 1 && (
        <label className="fc-field">
          <span>Project</span>
          <ChoiceSelect label="Project" value={p.project?.id ?? ''} options={p.projects.map((pr) => ({ value: pr.id, label: pr.name }))} onChange={p.onChangeProject} />
        </label>
      )}
      <Combobox
        label="Repository" value={p.repo} onChange={p.onChangeRepo}
        options={p.repoChoices.map((r) => ({ value: r, label: r }))}
        placeholder={p.observerMode ? 'observer/none' : 'owner/repo'}
      />
    </div>
    <label className="fc-field fc-field--checkbox">
      <input type="checkbox" checked={p.observerMode} onChange={(e) => p.onChangeObserverMode(e.target.checked)} />
      <span>Observer run (optional repo)</span>
    </label>
  </section>
);
