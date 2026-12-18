import React from 'react';
import { BookOpen, Moon, Sun, TerminalSquare } from 'lucide-react';

// The built guide (docs/user-guide/user-guide.html) is copied next to index.html by the frontend image.
export const USER_GUIDE_PATH = '/user-guide.html';

export interface CalmRailFooterProps {
  collapsed: boolean;
  theme: 'light' | 'dark';
  assistantOpen: boolean;
  onToggleAssistant: () => void;
  onToggleTheme: () => void;
}

// Collapsed, the footer keeps every control as an icon with its name as the accessible label, so
// nothing the expanded rail offers disappears when the rail is narrowed.
export const CalmRailFooter: React.FC<CalmRailFooterProps> = ({ collapsed, theme, assistantOpen, onToggleAssistant, onToggleTheme }) => {
  const themeLabel = theme === 'dark' ? 'Light Mode' : 'Dark Mode';
  const ThemeIcon = theme === 'dark' ? Sun : Moon;
  const iconOnly = (label: string) => (collapsed ? { 'aria-label': label, title: label } : {});
  return (
    <div className="nav-footer">
      <a className="nav-utility-btn" href={USER_GUIDE_PATH} target="_blank" rel="noopener" {...iconOnly('User Guide')}>
        <span className="nav-item-left"><BookOpen size={15} aria-hidden="true" />{!collapsed && 'User Guide'}</span>
        {!collapsed && <span aria-hidden="true">↗</span>}
      </a>
      <button type="button" className="nav-utility-btn" aria-pressed={assistantOpen} onClick={onToggleAssistant} {...iconOnly('Assistant & Terminal')}>
        <span className="nav-item-left"><TerminalSquare size={15} aria-hidden="true" />{!collapsed && 'Assistant & Terminal'}</span>
        {!collapsed && <kbd>⌘J</kbd>}
      </button>
      <button type="button" className="nav-utility-btn" onClick={onToggleTheme} {...iconOnly(themeLabel)}>
        <span className="nav-item-left"><ThemeIcon size={15} aria-hidden="true" />{!collapsed && themeLabel}</span>
      </button>
    </div>
  );
};
