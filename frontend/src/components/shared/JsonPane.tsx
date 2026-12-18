import React, { useMemo } from 'react';
import { prettyJson } from '../../core/jsonFormat';
import { jsonToViewLines, type ViewLine } from '../../core/viewLines';
import { ViewerPane } from './ViewerPane';

function textToViewLines(text: string): ViewLine[] {
  return text.split('\n').map((line, i) => ({
    id: `t${i}`, tone: 'plain', text: line, segments: [{ text: line, kind: 'text' }],
  }));
}

/** Pretty, colored JSON when `value` is (or parses as) structured JSON; otherwise plain text. */
export const JsonPane: React.FC<{ title: string; value: unknown; maxHeight?: number }> = ({ title, value, maxHeight }) => {
  const lines = useMemo(() => {
    const isJson = typeof value !== 'string' || prettyJson(value) !== null;
    return isJson ? jsonToViewLines(value) : textToViewLines(value as string);
  }, [value]);
  return <ViewerPane title={title} lines={lines} maxHeight={maxHeight} />;
};
