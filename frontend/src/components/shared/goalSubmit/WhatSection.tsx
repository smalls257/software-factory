import React from 'react';
import { AutoGrowTextarea } from './AutoGrowTextarea';
import { IssuePicker } from './IssuePicker';
import type { TrackerIssue } from './trackerIssues';

interface WhatSectionProps {
  issues: TrackerIssue[];
  selectedIssue: TrackerIssue | null;
  taskText: string;
  onSelectIssue: (issue: TrackerIssue | null) => void;
  onChangeTaskText: (text: string) => void;
}

export const WhatSection: React.FC<WhatSectionProps> = ({ issues, selectedIssue, taskText, onSelectIssue, onChangeTaskText }) => (
  <section className="fc-modal__section" aria-label="What to build">
    <h4>What to build</h4>
    <IssuePicker issues={issues} selected={selectedIssue} onSelect={onSelectIssue} />
    <label className="fc-field">
      <span>Goal / Task Description</span>
      <AutoGrowTextarea className="fc-textarea--tall" value={taskText} onChange={(e) => onChangeTaskText(e.target.value)} />
    </label>
  </section>
);
