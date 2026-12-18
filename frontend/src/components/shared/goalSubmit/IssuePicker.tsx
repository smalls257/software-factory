import React, { useState } from 'react';
import { Combobox } from './Combobox';
import type { TrackerIssue } from './trackerIssues';
import { WebLink } from '../WebLink';

interface IssuePickerProps {
  issues: TrackerIssue[];
  selected: TrackerIssue | null;
  onSelect: (issue: TrackerIssue | null) => void;
}

const IssueLink: React.FC<{ issue: TrackerIssue }> = ({ issue }) => {
  const tracker = issue.jiraIssueKey ? `Jira ${issue.jiraIssueKey}` : `GitHub #${issue.githubIssueNumber}`;
  if (!issue.url) return <span className="fc-issue-link">{tracker}</span>;
  return <WebLink className="fc-issue-link" href={issue.url}>{tracker} ↗</WebLink>;
};

export const IssuePicker: React.FC<IssuePickerProps> = ({ issues, selected, onSelect }) => {
  const [query, setQuery] = useState(selected?.label ?? '');
  const options = issues.map((i) => ({ value: i.label, label: i.label }));

  const onChange = (text: string) => {
    setQuery(text);
    if (selected && text !== selected.label) onSelect(null);
  };

  const onPick = (option: { value: string }) => {
    const issue = issues.find((i) => i.label === option.value);
    if (issue) onSelect(issue);
  };

  return (
    <div>
      <Combobox
        label="Issue" value={query} options={options} onChange={onChange} onPick={onPick}
        placeholder={issues.length ? 'Search open issues by number or title' : 'No open issues loaded'}
        hint="Picking an issue fills the description below. You can still edit it."
      />
      {selected && <IssueLink issue={selected} />}
    </div>
  );
};
