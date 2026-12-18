import React from 'react';
import { truncationNotice } from '../../core/logTruncation';

export const LogTruncationNotice: React.FC<{ loaded: number; total: number | null; onLoadMore: () => void }> = (
  { loaded, total, onLoadMore },
) => {
  const notice = truncationNotice(loaded, total);
  if (!notice) return null;
  return (
    <div className="cv-hint" role="status" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
      <span>{notice}</span>
      <button type="button" className="btn btn-sm" onClick={onLoadMore}>Load more</button>
    </div>
  );
};
