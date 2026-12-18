import React from 'react';
import { ChoiceSelect } from '../components/shared/ChoiceSelect';
import { Activity, FolderKanban, Library, Settings, Workflow, type LucideIcon } from 'lucide-react';
import { CALM_WORKSPACE_METAS, type CalmWorkspaceId } from '../core/studioTypes';
import { CalmRailFooter } from './CalmRailFooter';
import { useFactory } from '../state/useFactoryStore';

export interface CalmLeftRailProps {
  decisionCount: number;
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
}

// One recognizable icon per section; collapsed, the first letters (S, S, P, O, S) could not tell
// Sessions, Studio and Settings apart.
const SECTION_ICONS: Record<CalmWorkspaceId, LucideIcon> = {
  sessions: Activity, studio: Workflow, intake: FolderKanban, registry: Library, settings: Settings,
};

export const CalmLeftRail: React.FC<CalmLeftRailProps> = ({
  decisionCount, collapsed = false, onToggleCollapsed,
}) => {
  const { state, actions } = useFactory();
  const theme = state.studioSurface?.theme ?? 'light';
  const assistantOpen = state.studioSurface?.assistantOpen ?? false;
  const sourcesCount = state.hubSurface?.sources.length ?? 0;

  const badgeFor = (id: CalmWorkspaceId): { text: string; warn: boolean } | null => {
    if (id === 'sessions' && decisionCount > 0) {
      return { text: `${decisionCount} need you`, warn: true };
    }
    if (id === 'studio') return { text: 'Macro + DAG', warn: false };
    if (id === 'registry' && sourcesCount > 0) return { text: `${sourcesCount} ${sourcesCount === 1 ? 'source' : 'sources'}`, warn: false };
    return null;
  };

  return (
    <aside className={`nav-rail${collapsed ? ' nav-rail--collapsed' : ''}`} aria-label="Primary navigation">
      <div className="brand-block">
        <div className="brand-row">
          <span className="brand-mark" aria-hidden="true">SF</span>
          {!collapsed && <div className="brand-name">Software Factory</div>}
          <button
            type="button"
            className="rail-toggle"
            aria-label={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            aria-expanded={!collapsed}
            title={collapsed ? 'Expand navigation' : 'Collapse navigation'}
            onClick={onToggleCollapsed}
          >
            {collapsed ? '»' : '«'}
          </button>
        </div>
        {!collapsed && <label className="project-select-wrap" htmlFor="calm-project-filter">
          <span className="sr-only">Filter by project</span>
          <ChoiceSelect
            id="calm-project-filter"
            className="project-select"
            label="Project filter"
            value={state.selection.projectId ?? ''}
            options={[{ value: '', label: 'All Projects' }, ...state.projects.map((p) => ({ value: p.id, label: p.name }))]}
            onChange={(value) => actions.updateSelection({ projectId: value || null })}
          />
        </label>}
      </div>

      <nav className="nav-list" aria-label="Workspace sections">
        {CALM_WORKSPACE_METAS.map((item) => {
          const badge = badgeFor(item.id);
          const isActive = state.activeShell === item.id;
          const Icon = SECTION_ICONS[item.id];
          return (
            <button
              key={item.id}
              type="button"
              className={`nav-item${isActive ? ' active' : ''}`}
              aria-current={isActive ? 'page' : undefined}
              aria-label={collapsed ? item.label : undefined}
              title={collapsed ? item.label : undefined}
              onClick={() => actions.switchShell(item.id)}
            >
              <span className="nav-item-left"><Icon size={16} aria-hidden="true" />{!collapsed && item.label}</span>
              {badge && !collapsed && (
                <span className={`nav-badge${badge.warn ? '' : ' nav-badge--subtle'}`}>
                  {badge.text}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <CalmRailFooter
        collapsed={collapsed} theme={theme} assistantOpen={assistantOpen}
        onToggleAssistant={() => actions.studioActions?.setStudioSurface({ assistantOpen: !assistantOpen })}
        onToggleTheme={() => actions.studioActions?.toggleTheme(theme)}
      />
    </aside>
  );
};
