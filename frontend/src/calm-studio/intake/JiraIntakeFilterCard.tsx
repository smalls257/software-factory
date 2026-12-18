import React from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import { buildJqlPreview, type JiraIntakeFilter } from '../../core/studioTypes';

const ISSUE_TYPES = ['Story', 'Bug', 'Task', 'Sub-task'] as const;
const STATUS_CHOICES = ['Ready for Dev', 'In Triage', 'In Progress', 'To Do'] as const;

const splitList = (raw: string) => raw.split(',').map((s) => s.trim()).filter(Boolean);

const ChipGroup: React.FC<{ label: string; choices: readonly string[]; selected: string[]; onToggle: (v: string) => void }> = ({ label, choices, selected, onToggle }) => (
  <div className="field-group">
    <span className="field-label">{label}</span>
    <div className="chip-toggle-wrap" role="group" aria-label={label}>
      {choices.map((choice) => {
        const on = selected.includes(choice);
        return <button key={choice} type="button" aria-pressed={on} className={`chip-toggle${on ? ' on' : ''}`} onClick={() => onToggle(choice)}>{on ? '✓ ' : ''}{choice}</button>;
      })}
    </div>
  </div>
);

export const JiraIntakeFilterCard: React.FC<{
  filter: JiraIntakeFilter; jiraKey: string; onChange: (next: JiraIntakeFilter) => void;
}> = ({ filter, jiraKey, onChange }) => {
  const toggle = (key: 'issueTypes' | 'statuses', val: string) => {
    const list = filter[key];
    onChange({ ...filter, [key]: list.includes(val) ? list.filter((v) => v !== val) : [...list, val] });
  };
  const isAuto = filter.intakeMode === 'auto_run';
  return (
    <div className="calm-card">
      <div className="intake-card-head">
        <h3 className="intake-h3">Jira Intake Filter ({jiraKey})<InfoTip about="Jira intake filter" text="Chooses which Jira tickets this project picks up. Manual Queue lists matches for you to run one by one; Auto-Launch starts a run for each match." /></h3>
        <button type="button" aria-pressed={isAuto} className={`btn btn-sm${isAuto ? ' btn-ok' : ''}`} onClick={() => onChange({ ...filter, intakeMode: isAuto ? 'manual_queue' : 'auto_run' })}>
          {isAuto ? 'Auto-Launch Matching Tickets' : 'Manual Queue (Pick & Run)'}
        </button>
      </div>
      <ChipGroup label="Issue Types" choices={ISSUE_TYPES} selected={filter.issueTypes} onToggle={(v) => toggle('issueTypes', v)} />
      <ChipGroup label="Allowed Statuses" choices={STATUS_CHOICES} selected={filter.statuses} onToggle={(v) => toggle('statuses', v)} />
      <div className="grid-3">
        <div className="field-group"><label className="field-label" htmlFor="ps-inc">Include Labels</label><input id="ps-inc" className="input mono" value={filter.includeLabels.join(', ')} onChange={(e) => onChange({ ...filter, includeLabels: splitList(e.target.value) })} /></div>
        <div className="field-group"><label className="field-label" htmlFor="ps-exc">Exclude Labels</label><input id="ps-exc" className="input mono" value={filter.excludeLabels.join(', ')} onChange={(e) => onChange({ ...filter, excludeLabels: splitList(e.target.value) })} /></div>
        <div className="field-group"><label className="field-label" htmlFor="ps-epic">Parent Epic Key</label><input id="ps-epic" className="input mono" value={filter.parentEpic || ''} placeholder="PAY-400" onChange={(e) => onChange({ ...filter, parentEpic: e.target.value || null })} /></div>
      </div>
      <div className="field-label">Live JQL Filter Preview</div>
      <div className="jql-preview" data-testid="live-jql-preview">{buildJqlPreview(jiraKey, filter)}</div>
    </div>
  );
};

export const JiraNotConnectedCard: React.FC = () => (
  <div className="calm-card" aria-label="Jira not connected">
    <h3 className="intake-h3">Issue scope</h3>
    <p className="intake-note">This project reads issues from its attached GitHub repositories. Filter and start work from the All Issues tab.</p>
    <p className="intake-note">Connect Jira to filter by Jira issue types, statuses and labels: enter a Jira Project Key and save the bindings.</p>
  </div>
);
