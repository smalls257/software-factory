import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { createEmptyJiraIntakeFilter } from '../../core/studioTypes';
import { useFactory } from '../../state/useFactoryStore';
import { STARTER_LOOPS } from '../../core/starterLibrary';
import { STACK_CHOICES } from './scopeSlots';

const STACK_OPTIONS = [{ value: '', label: 'Not set: choose a stack' }, ...STACK_CHOICES.map((s) => ({ value: s, label: s }))];

export interface NewProjectModalProps {
  onClose: () => void;
}

export const NewProjectModal: React.FC<NewProjectModalProps> = ({ onClose }) => {
  const { actions } = useFactory();
  const [name, setName] = useState('');
  const [repo, setRepo] = useState('');
  const [jiraKey, setJiraKey] = useState('');
  const [stack, setStack] = useState('');

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !repo.trim()) return;
    const created = await actions.createProject({
      name: name.trim(),
      jiraProjectKey: jiraKey.trim() || undefined,
      repo: { repo: repo.trim(), techStack: stack.trim() || undefined },
    });
    if (!created) return;
    await actions.studioActions?.updateProjectConfig(created.id, {
      defaultLoopRef: STARTER_LOOPS.deliverFeature,
      slotOverrides: stack.trim() ? { stack: stack.trim() } : {},
      intakeFilter: { ...createEmptyJiraIntakeFilter(), issueTypes: ['Story', 'Sub-task'] },
      jiraProjectKey: jiraKey.trim() || null,
    });
    actions.updateSelection({ projectId: created.id });
    onClose();
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Create project inheriting org defaults">
      <form className="modal-card" onSubmit={(e) => void submit(e)}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>New Project (Inherits Org Catalog Automatically)</h2>
          <button type="button" className="drawer-close" aria-label="Close new project modal" onClick={onClose}>×</button>
        </div>
        <div className="grid-2">
          <div className="field-group">
            <label className="field-label" htmlFor="np-name">Project Name</label>
            <input id="np-name" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="orders-service" required />
          </div>
          <div className="field-group">
            <label className="field-label" htmlFor="np-repo">GitHub Repository</label>
            <input id="np-repo" className="input mono" value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="org/orders-service" required />
          </div>
        </div>
        <div className="grid-2">
          <div className="field-group">
            <label className="field-label" htmlFor="np-jira">Jira Project Key (optional)</label>
            <input id="np-jira" className="input mono" value={jiraKey} onChange={(e) => setJiraKey(e.target.value)} placeholder="ORD" />
          </div>
          <div className="field-group">
            <label className="field-label" htmlFor="np-stack">${'{stack}'} Override</label>
            <ChoiceSelect id="np-stack" className="mono" label="${stack} Override" value={stack} options={STACK_OPTIONS} onChange={setStack} />
          </div>
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary">Create &amp; Inherit Org Defaults</button>
        </div>
      </form>
    </div>
  );
};
