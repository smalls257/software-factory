import React from 'react';
import { formatAbsoluteLocal, formatRelativeTime } from '../../core/timeFormat';

export const RelativeTime: React.FC<{ iso: string }> = ({ iso }) => (
  <time dateTime={iso} title={formatAbsoluteLocal(iso)}>{formatRelativeTime(iso)}</time>
);
