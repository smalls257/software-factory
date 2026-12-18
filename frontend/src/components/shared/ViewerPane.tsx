import React, { useState } from 'react';
import type { ViewLine } from '../../core/viewLines';
import { ContentViewer } from './ContentViewer';
import { LineList } from './LineList';

export interface ViewerPaneProps {
  title: string;
  lines: ViewLine[];
  maxHeight?: number;
  emptyText?: string;
}

/** Inline, colored pane of lines with a pop-out into the full-size ContentViewer. */
export const ViewerPane: React.FC<ViewerPaneProps> = ({ title, lines, maxHeight = 220, emptyText }) => {
  const [poppedOut, setPoppedOut] = useState(false);
  return (
    <div className="cv-pane">
      <button type="button" className="btn btn-sm cv-popout" aria-label={`Pop out ${title}`} onClick={() => setPoppedOut(true)}>
        Pop out ⤢
      </button>
      <div className="cv-scroll" style={{ maxHeight }}><LineList lines={lines} emptyText={emptyText} /></div>
      {poppedOut && <ContentViewer title={title} lines={lines} onClose={() => setPoppedOut(false)} />}
    </div>
  );
};
