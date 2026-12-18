import React, { useState } from 'react';
import { publishedVersionsByLoop } from '../../core/newestRefs';
import { LoopBindingSelect } from '../../components/shared/LoopBindingSelect';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import { buildTriggerFiring, getTriggerFiringMeta, TRIGGER_FIRING_KINDS, type TriggerFiringKind } from '../../core/triggerFiring';
import type { TriggerApproval, TriggerConcurrency } from '../../core/triggerTypes';
import type { Project } from '../../core/executionTypes';
import { useFactory } from '../../state/useFactoryStore';
import { ChoiceField } from './ChoiceField';
import { FIRING_KIND_LABELS, choicesFor } from './triggerChoices';
import { TriggerSandboxFields } from './TriggerSandboxFields';
import { NO_SANDBOX_CHOICE, applySandboxBindings } from '../../core/triggerSandbox';
import { useRepoCatalog } from './useRepoCatalog';

const FIRING_KIND_OPTIONS = TRIGGER_FIRING_KINDS.map((k) => ({ value: k, label: FIRING_KIND_LABELS[k] }));
const APPROVAL_OPTIONS = [{ value: 'none', label: 'Start automatically' }, { value: 'before_start', label: 'Ask a person before starting' }];
const CONCURRENCY_OPTIONS = [{ value: 'serialize', label: 'Run one at a time' }, { value: 'allow_parallel', label: 'Allow parallel runs' }];

const NO_REPO = 'observer/none';

export const TriggerCreateForm: React.FC<{ project: Project | null; loopChoices: string[] }> = ({ project, loopChoices }) => {
  const { state, actions } = useFactory();
  const [name, setName] = useState('');
  const [kind, setKind] = useState<TriggerFiringKind>('pull_request');
  const [detail, setDetail] = useState('');
  const [secondary, setSecondary] = useState('');
  const [loopRef, setLoopRef] = useState(project?.defaultLoopRef || loopChoices[0] || '');
  const [repo, setRepo] = useState(project?.repos[0]?.repo ?? NO_REPO);
  const [approval, setApproval] = useState<TriggerApproval>('none');
  const [concurrency, setConcurrency] = useState<TriggerConcurrency>('serialize');
  const [sandbox, setSandbox] = useState(NO_SANDBOX_CHOICE);
  const catalog = useRepoCatalog(repo === NO_REPO ? '' : repo);
  const meta = getTriggerFiringMeta(kind);
  const choices = choicesFor(kind, catalog.branches, catalog.workflows);
  const repoChoices = [...(project?.repos.map((r) => r.repo) ?? []), NO_REPO];

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!project || !name.trim() || !loopRef) return;
    const ok = await actions.createTrigger(project.id, {
      name: name.trim(), loop_ref: loopRef, repo,
      bindings: applySandboxBindings({}, sandbox), firing: buildTriggerFiring(kind, detail, { secondary }), approval, concurrency,
    });
    if (ok) { setName(''); setDetail(''); setSecondary(''); setSandbox(NO_SANDBOX_CHOICE); }
  };
  const changeKind = (next: TriggerFiringKind) => { setKind(next); setDetail(getTriggerFiringMeta(next).defaultDetail); setSecondary(''); };

  return (
    <form className="calm-card intake-section" onSubmit={(e) => void create(e)}>
      <h3 className="intake-h3">Create Automation Trigger</h3>
      <p className="intake-note">A trigger starts a session on its own: when the event you pick happens in the repository, the chosen loop runs. Use Approval to require a person to confirm each start.</p>
      <div className="grid-3">
        <div className="field-group"><label className="field-label" htmlFor="trig-name">Trigger Name</label><input id="trig-name" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="auto-review-prs" required /></div>
        <div className="field-group">
          <label className="field-label" htmlFor="trig-kind">Fires when</label>
          <ChoiceSelect id="trig-kind" label="Fires when" value={kind} options={FIRING_KIND_OPTIONS} onChange={(value) => changeKind(value as TriggerFiringKind)} />
        </div>
        <div className="field-group">
          <label className="field-label" htmlFor="trig-loop">Target Loop</label><InfoTip about="Target Loop" text="The exact loop version that runs each time this trigger fires." />
          <LoopBindingSelect id="trig-loop" label="Target Loop" value={loopRef} publishedVersions={publishedVersionsByLoop(state.loops)} onChange={setLoopRef} />
        </div>
      </div>
      <div className="grid-3">
        <div className="field-group">
          <label className="field-label" htmlFor="trig-repo">Repository</label>
          <ChoiceSelect id="trig-repo" className="mono" label="Repository" value={repo} options={repoChoices.map((rc) => ({ value: rc, label: rc === NO_REPO ? 'No repository (observer only)' : rc }))} onChange={setRepo} />
        </div>
        {meta.hasDetail && <ChoiceField id="trig-detail" label={meta.detailLabel} value={detail} placeholder={meta.placeholder} choices={choices.detail} onChange={setDetail} />}
        {meta.secondaryLabel && <ChoiceField id="trig-secondary" label={meta.secondaryLabel} value={secondary} placeholder={meta.secondaryPlaceholder} choices={choices.secondary} onChange={setSecondary} />}
      </div>
      {catalog.error && <div className="intake-warning" role="alert">Could not load branches and workflows for {repo}: {catalog.error}. Type the value instead.</div>}
      <div className="intake-card-head intake-card-head--wrap">
        <div className="intake-toolbar">
          <div className="field-group"><label className="field-label" htmlFor="trig-approval">Approval</label><InfoTip about="Approval" text="Start automatically runs the loop as soon as the event arrives. Ask a person first holds each start until someone approves it." />
            <ChoiceSelect id="trig-approval" label="Approval" value={approval} options={APPROVAL_OPTIONS} onChange={(value) => setApproval(value as TriggerApproval)} /></div>
          <div className="field-group"><label className="field-label" htmlFor="trig-conc">Overlapping events</label><InfoTip about="Overlapping events" text="What to do when a new event arrives while an earlier run from this trigger is still going: queue it behind the earlier one, or run both at once." />
            <ChoiceSelect id="trig-conc" label="Overlapping events" value={concurrency} options={CONCURRENCY_OPTIONS} onChange={(value) => setConcurrency(value as TriggerConcurrency)} /></div>
          <TriggerSandboxFields choice={sandbox} onChange={setSandbox} />
        </div>
        <button type="submit" className="btn btn-primary btn-sm" disabled={!project}>+ Create Trigger</button>
      </div>
    </form>
  );
};
