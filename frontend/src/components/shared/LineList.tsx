import React, { useEffect, useRef } from 'react';
import type { Segment, ViewLine } from '../../core/viewLines';

function segmentClass(seg: Segment): string {
  const mark = seg.mark === 'current' ? ' cv-mark cv-mark-current' : seg.mark ? ' cv-mark' : '';
  return `cv-seg cv-${seg.kind}${mark}`;
}

const SegmentSpan: React.FC<{ seg: Segment }> = ({ seg }) => {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    if (seg.mark === 'current') ref.current?.scrollIntoView?.({ block: 'center' });
  }, [seg.mark]);
  return <span ref={ref} className={segmentClass(seg)} data-current={seg.mark === 'current' || undefined}>{seg.text}</span>;
};

export const LineList: React.FC<{ lines: ViewLine[]; emptyText?: string }> = ({ lines, emptyText = 'Nothing to show.' }) => {
  if (lines.length === 0) return <div className="cv-empty">{emptyText}</div>;
  return (
    <div className="cv-lines" role="log">
      {lines.map((line) => (
        <div key={line.id} className={`cv-line cv-tone-${line.tone}`}>
          {line.segments.map((seg, i) => <SegmentSpan key={i} seg={seg} />)}
        </div>
      ))}
    </div>
  );
};
