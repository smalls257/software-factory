import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { GitHubCicdTab } from '../../components/shared/GitHubCicdTab';
import { useFactory } from '../../state/useFactoryStore';
import './intake.css';
import { AllIssuesTab } from './AllIssuesTab';
import { resolveMultiRepoContext } from './multiRepoContext';
import { AutomationTriggersTab } from './AutomationTriggersTab';
import { ProjectScopeTab } from './ProjectScopeTab';
import { useRepoCatalog } from './useRepoCatalog';

type IntakeSubTabId = 'scope' | 'issues' | 'cicd' | 'triggers';

const INTAKE_TABS: ReadonlyArray<{ id: IntakeSubTabId; label: string }> = [
  { id: 'scope', label: 'Project Scope & Intake' },
  { id: 'issues', label: 'All Issues (GitHub & Jira)' },
  { id: 'cicd', label: 'CI/CD & Cloud Deploys' },
  { id: 'triggers', label: 'Automation Triggers' },
];

const CicdWorkspaceBridge: React.FC<{ activeRepo: string }> = ({ activeRepo }) => {
  const { state, actions } = useFactory();
  const ha = actions.hubActions;
  const catalog = useRepoCatalog(activeRepo);
  return (
    <GitHubCicdTab
      activeRepo={activeRepo}
      runs={state.runs}
      workflowRuns={state.hubSurface?.workflowRuns ?? []}
      workflowJobs={state.hubSurface?.workflowJobs ?? []}
      selectedWorkflowRunId={state.hubSurface?.selectedWorkflowRunId ?? null}
      deployments={state.hubSurface?.deployments ?? []}
      deploymentsUnavailable={state.hubSurface?.deploymentsUnavailable ?? null}
      busy={Boolean(state.loading.github)}
      workflowFiles={catalog.workflows}
      branchNames={catalog.branches}
      catalogError={catalog.error}
      onRefreshCicd={() => { if (activeRepo) void ha?.refreshCicd(activeRepo); }}
      onLoadJobs={(runId) => { if (activeRepo) void ha?.refreshWorkflowJobs(activeRepo, runId); }}
      onDispatchWorkflow={(wf, ref) => (activeRepo && ha ? ha.dispatchWorkflow(activeRepo, wf, { ref }) : Promise.resolve(false))}
      onApproveGate={(runId) => void actions.approveGate(runId)}
      onRejectGate={(runId) => void actions.rejectGate(runId)}
    />
  );
};

export const ProjectIntakeWorkspace: React.FC = () => {
  const { state, actions } = useFactory();
  const [activeTab, setActiveTab] = useState<IntakeSubTabId>(() =>
    state.selection.entityKind === 'trigger' ? 'triggers' : 'scope',
  );
  const project = state.projects.find((p) => p.id === state.selection.projectId) || state.projects[0] || null;
  const { activeRepo, repoChoices } = resolveMultiRepoContext(
    project, state.hubSurface?.selectedGitHubRepo, state.hubSurface?.githubRepos,
  );

  useEffect(() => {
    if (state.selection.entityKind === 'trigger') {
      setActiveTab('triggers');
      actions.updateSelection({ entityKind: null });
    }
  }, [state.selection.entityKind, actions]);

  return (
    <div className="container-calm">
      <div className="filter-bar">
        <div className="segmented-tabs" role="tablist" aria-label="Project intake sections">
          {INTAKE_TABS.map((tab) => (
            <button key={tab.id} type="button" role="tab" aria-selected={activeTab === tab.id} className={`segmented-tab${activeTab === tab.id ? ' active' : ''}`} onClick={() => setActiveTab(tab.id)}>
              {tab.label}
            </button>
          ))}
        </div>
        {activeTab === 'cicd' && repoChoices.length > 0 && (
          <ChoiceSelect
            className="mono choice-select__button--repo" label="CI/CD repository" value={activeRepo}
            options={repoChoices.map((r) => ({ value: r, label: r }))} onChange={(repo) => void actions.hubActions?.refreshCicd(repo)}
          />
        )}
      </div>

      {activeTab === 'scope' && <ProjectScopeTab />}
      {activeTab === 'issues' && <AllIssuesTab />}
      {activeTab === 'cicd' && <CicdWorkspaceBridge activeRepo={activeRepo} />}
      {activeTab === 'triggers' && <AutomationTriggersTab />}
    </div>
  );
};
