import React from 'react';

type AssistantTab = 'chat' | 'terminal';
const TAB_LABELS: Record<AssistantTab, string> = { chat: 'Assistant', terminal: 'Terminal' };

interface AssistantDrawerHeadProps {
  activeTab: AssistantTab; onSelectTab: (tab: AssistantTab) => void; onClose: () => void;
}

export const AssistantDrawerHead: React.FC<AssistantDrawerHeadProps> = ({ activeTab, onSelectTab, onClose }) => (
  <div className="drawer-head">
    <div className="segmented-tabs" role="tablist">
      {(Object.keys(TAB_LABELS) as AssistantTab[]).map((tab) => (
        <button key={tab} type="button" role="tab" aria-selected={activeTab === tab}
          className={`segmented-tab${activeTab === tab ? ' active' : ''}`} onClick={() => onSelectTab(tab)}>
          {TAB_LABELS[tab]}
        </button>
      ))}
    </div>
    <button type="button" className="drawer-close" aria-label="Close assistant" onClick={onClose}>×</button>
  </div>
);
