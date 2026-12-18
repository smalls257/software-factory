import React from 'react';
import { PanelResizeHandle } from './PanelResizeHandle';
import { usePanelWidth } from './usePanelWidth';

export interface ResizableDrawerProps {
  storageKey: string;
  label: string;
  defaultWidth?: number;
  min?: number;
  max?: number;
  children: React.ReactNode;
}

/** Wraps a right-hand drawer so its left edge can be dragged; the drawer fills the wrapper width. */
export const ResizableDrawer: React.FC<ResizableDrawerProps> = ({
  storageKey, label, defaultWidth = 440, min = 320, max = 900, children,
}) => {
  const { width, resize, reset } = usePanelWidth({ storageKey, defaultWidth, min, max });
  return (
    <div className="resizable-drawer" style={{ width }}>
      <PanelResizeHandle
        label={label} width={width} min={min} max={max}
        growsToward="left" onResize={resize} onReset={reset}
        style={{ left: -3 }}
      />
      {children}
    </div>
  );
};
