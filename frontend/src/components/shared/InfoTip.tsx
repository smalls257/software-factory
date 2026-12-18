import React, { useId } from 'react';

// Explains a heading whose meaning is not obvious from its words. It is a focusable button so
// keyboard users can reach it, and the text is wired as its description for screen readers.
export const InfoTip: React.FC<{ text: string; about?: string }> = ({ text, about }) => {
  const bubbleId = useId();
  return (
    <button type="button" className="info-tip" aria-label={about ? `About ${about}` : 'More information'} aria-describedby={bubbleId}>
      i
      <span id={bubbleId} role="tooltip" className="info-tip__bubble">{text}</span>
    </button>
  );
};

// A section label with an optional info tip beside it.
export const FieldHeading: React.FC<{ label: string; tip?: string; className?: string }> = ({ label, tip, className = 'field-label' }) => (
  <div className={className}>
    {label}
    {tip && <InfoTip text={tip} about={label} />}
  </div>
);
