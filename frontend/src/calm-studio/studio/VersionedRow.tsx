import React from 'react';

export interface VersionedRowProps {
  name: string;
  /** The newest version; older versions are not offered for new work. */
  version: number;
  active?: boolean;
  badge?: React.ReactNode;
  badgeTitle?: string;
  actionPrefix?: string;
  onActivate: () => void;
}

/** One list row per name, always at its newest version. */
export const VersionedRow: React.FC<VersionedRowProps> = ({
  name, version, active = false, badge, badgeTitle, actionPrefix = '', onActivate,
}) => (
  <div className={`versioned-row${active ? ' active' : ''}`}>
    <button type="button" className="versioned-row-main" title={`${name}@${version}`} aria-current={active || undefined} onClick={onActivate}>
      <span className="versioned-row-name">{actionPrefix}{name}</span>
    </button>
    <span className="versioned-row-version-fixed">v{version}</span>
    {badge && <span className="pill versioned-row-badge" title={badgeTitle}>{badge}</span>}
  </div>
);
