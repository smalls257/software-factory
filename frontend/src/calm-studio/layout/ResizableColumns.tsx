import React from 'react';
import { PanelResizeHandle } from './PanelResizeHandle';
import { usePanelWidth, type PanelWidthSpec } from './usePanelWidth';

export interface ResizableColumnsProps {
  className: string;
  left: PanelWidthSpec & { label: string };
  right?: PanelWidthSpec & { label: string };
  style?: React.CSSProperties;
  children: React.ReactNode;
}

const NO_RIGHT: PanelWidthSpec = { storageKey: null, defaultWidth: 0, min: 0, max: 0 };

/** Grid of [left | flexible | right?] whose side columns are draggable and remembered per panel. */
export const ResizableColumns: React.FC<ResizableColumnsProps> = ({
  className, left, right, style, children,
}) => {
  const leftPanel = usePanelWidth(left);
  const rightPanel = usePanelWidth(right ?? NO_RIGHT);
  const columns = right
    ? `${leftPanel.width}px minmax(0, 1fr) ${rightPanel.width}px`
    : `${leftPanel.width}px minmax(0, 1fr)`;

  return (
    <div className={className} style={{ ...style, gridTemplateColumns: columns, position: 'relative' }}>
      {children}
      <PanelResizeHandle
        label={left.label} width={leftPanel.width} min={left.min} max={left.max}
        growsToward="right" onResize={leftPanel.resize} onReset={leftPanel.reset}
        style={{ left: leftPanel.width - 3 }}
      />
      {right && (
        <PanelResizeHandle
          label={right.label} width={rightPanel.width} min={right.min} max={right.max}
          growsToward="left" onResize={rightPanel.resize} onReset={rightPanel.reset}
          style={{ right: rightPanel.width - 3 }}
        />
      )}
    </div>
  );
};
