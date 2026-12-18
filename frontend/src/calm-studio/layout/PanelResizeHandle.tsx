import React, { useRef } from 'react';

export interface PanelResizeHandleProps {
  label: string;
  width: number;
  min: number;
  max: number;
  /** Direction the panel grows when the pointer moves: a panel left of the content grows rightward. */
  growsToward: 'right' | 'left';
  onResize: (next: number) => void;
  onReset?: () => void;
  style?: React.CSSProperties;
}

const KEY_STEP = 16;
const KEY_STEP_LARGE = 64;

export const PanelResizeHandle: React.FC<PanelResizeHandleProps> = ({
  label, width, min, max, growsToward, onResize, onReset, style,
}) => {
  const drag = useRef<{ startX: number; startWidth: number } | null>(null);
  const sign = growsToward === 'right' ? 1 : -1;

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    drag.current = { startX: e.clientX, startWidth: width };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    onResize(drag.current.startWidth + sign * (e.clientX - drag.current.startX));
  };
  const endDrag = () => { drag.current = null; };

  const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? KEY_STEP_LARGE : KEY_STEP;
    const next = nextWidthForKey(e.key, width, step, sign, min, max);
    if (next === null) return;
    e.preventDefault();
    onResize(next);
  };

  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={width}
      aria-valuemin={min}
      aria-valuemax={max}
      tabIndex={0}
      className="panel-resize-handle"
      style={style}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onKeyDown={onKeyDown}
      onDoubleClick={onReset}
    />
  );
};

function nextWidthForKey(
  key: string, width: number, step: number, sign: 1 | -1, min: number, max: number,
): number | null {
  if (key === 'ArrowRight') return width + sign * step;
  if (key === 'ArrowLeft') return width - sign * step;
  if (key === 'Home') return min;
  if (key === 'End') return max;
  return null;
}
