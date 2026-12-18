import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from './ChoiceSelect';
import { Play, RefreshCw } from 'lucide-react';

export interface WorkflowDispatchFormProps {
  activeRepo: string;
  busy: boolean;
  workflowFiles: string[];
  branchNames: string[];
  catalogError: string | null;
  onRefreshCicd: () => void;
  onDispatch: (workflow: string, ref: string) => Promise<boolean>;
}

/** Only files that exist in the repo can be dispatched; nothing is prefilled from another project. */
function workflowChoices(workflowFiles: string[]) {
  const placeholder = workflowFiles.length === 0 ? 'No workflows found' : 'Choose a workflow…';
  return [{ value: '', label: placeholder }, ...workflowFiles.map((wf) => ({ value: wf, label: wf }))];
}

function branchChoices(branchNames: string[]) {
  if (branchNames.length === 0) return [{ value: '', label: 'No branches loaded' }];
  return branchNames.map((b) => ({ value: b, label: b }));
}

export const WorkflowDispatchForm: React.FC<WorkflowDispatchFormProps> = ({
  activeRepo, busy, workflowFiles, branchNames, catalogError, onRefreshCicd, onDispatch,
}) => {
  const [workflow, setWorkflow] = useState('');
  const [ref, setRef] = useState('');

  useEffect(() => { setWorkflow(workflowFiles.length === 1 ? workflowFiles[0] : ''); }, [workflowFiles]);
  useEffect(() => { setRef(branchNames.includes('main') ? 'main' : (branchNames[0] ?? '')); }, [branchNames]);

  const canDispatch = !busy && Boolean(activeRepo) && workflowFiles.includes(workflow) && Boolean(ref.trim());
  const submit = (e: React.FormEvent) => { e.preventDefault(); if (canDispatch) void onDispatch(workflow, ref.trim()); };

  return (
    <form className="fc-drawer-card fc-drawer-form__grid" onSubmit={submit}>
      <label className="fc-field">
        <span>Workflow File</span>
        <ChoiceSelect label="Workflow File" value={workflow} options={workflowChoices(workflowFiles)} onChange={setWorkflow} disabled={workflowFiles.length === 0} />
      </label>
      <label className="fc-field">
        <span>Branch / Ref</span>
        <ChoiceSelect label="Branch / Ref" value={ref} options={branchChoices(branchNames)} onChange={setRef} disabled={branchNames.length === 0} />
      </label>
      {catalogError && <div className="fc-drawer__empty fc-field--wide" role="alert">Could not load workflows and branches: {catalogError}</div>}
      <div className="fc-drawer-card__actions fc-field--wide">
        <button type="button" className="fc-btn fc-btn--primary" disabled={busy || !activeRepo} onClick={onRefreshCicd}>
          <RefreshCw size={12} aria-hidden="true" /><span>Refresh CI/CD</span>
        </button>
        <button type="submit" className="fc-btn" disabled={!canDispatch} title={canDispatch ? undefined : 'Choose a workflow file that exists in this repo'}>
          <Play size={12} aria-hidden="true" /><span>Dispatch Workflow</span>
        </button>
      </div>
    </form>
  );
};
