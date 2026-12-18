import React, { useEffect, useState } from 'react';
import { publishedVersionsByLoop } from '../../core/newestRefs';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { engineChoiceOptions } from '../../core/engineChoice';
import { useFactory } from '../../state/useFactoryStore';
import './intake.css';
import { JiraIntakeFilterCard, JiraNotConnectedCard } from './JiraIntakeFilterCard';
import { MatchingTicketsTable } from './MatchingTicketsTable';
import { NewProjectModal } from './NewProjectModal';
import { ProjectQualityCard } from './ProjectQualityCard';
import { ProjectReposPanel } from './ProjectReposPanel';
import { ScopeBindingsCard } from './ScopeBindingsCard';
import { draftToConfig, useScopeDraft } from './useScopeDraft';
import { useRepoCatalog } from './useRepoCatalog';


export const ProjectScopeTab: React.FC = () => {
  const { state, actions } = useFactory();
  const project = state.projects.find((p) => p.id === state.selection.projectId) || state.projects[0] || null;
  const { draft, patch } = useScopeDraft(project);
  const [wizardOpen, setWizardOpen] = useState(false);
  const catalog = useRepoCatalog(project?.repos[0]?.repo ?? '');
  const jiraConnected = Boolean(project?.jiraProjectKey);

  useEffect(() => {
    if (project?.jiraProjectKey) void actions.studioActions?.refreshFilteredJiraIssues(project.id);
  }, [project?.id, project?.updatedAt]);

  const save = async () => {
    if (!project) return;
    const updated = await actions.studioActions?.updateProjectConfig(project.id, draftToConfig(draft));
    if (updated?.jiraProjectKey) await actions.studioActions?.refreshFilteredJiraIssues(updated.id);
  };

  return (
    <div>
      <div className="calm-card intake-project-bar">
        <div className="intake-project-pick">
          <ChoiceSelect
            label="Scope project" value={project?.id || ''}
            options={state.projects.map((p) => ({ value: p.id, label: `${p.name} (${p.repos[0]?.repo || 'no-repo'})` }))}
            onChange={(value) => actions.updateSelection({ projectId: value || null })}
          />
          <span className="pill pill--org">Inherits {state.loops.length} Org Loops · {state.agentDefinitions.length} Agents · {state.catalogNodes.length} Tools</span>
        </div>
        <button type="button" className="btn btn-primary btn-sm" onClick={() => setWizardOpen(true)}>+ New Project (Inherit Org Defaults)</button>
      </div>

      <ProjectReposPanel project={project} />
      <ProjectQualityCard project={project} />

      <div className="grid-2 intake-section">
        <ScopeBindingsCard draft={draft} publishedVersions={publishedVersionsByLoop(state.loops)} workflowFiles={catalog.workflows} detectedStack={project?.repos[0]?.techStack ?? null} engineOptions={engineChoiceOptions(state.harness?.platformSettings)} disabled={!project} onChange={patch} onSave={() => void save()} />
        {jiraConnected ? <JiraIntakeFilterCard filter={draft.filter} jiraKey={project?.jiraProjectKey ?? ''} onChange={(filter) => patch({ filter })} /> : <JiraNotConnectedCard />}
      </div>

      {project && jiraConnected && (
        <MatchingTicketsTable project={project} issues={state.studioSurface?.filteredJiraIssues ?? []} onRefresh={() => void actions.studioActions?.refreshFilteredJiraIssues(project.id)} onRun={(key) => void actions.studioActions?.runJiraIssue(project.id, key)} />
      )}
      {wizardOpen && <NewProjectModal onClose={() => setWizardOpen(false)} />}
    </div>
  );
};
