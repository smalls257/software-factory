import type { PanelWidthSpec } from './usePanelWidth';

type LabeledSpec = PanelWidthSpec & { label: string };

const spec = (storageKey: string, label: string, defaultWidth: number, min: number, max: number): LabeledSpec =>
  ({ storageKey, label, defaultWidth, min, max });

export const STUDIO_PALETTE_PANEL = spec('calm.panel.studio-palette', 'Resize palette panel', 248, 180, 520);
export const STUDIO_INSPECTOR_PANEL = spec('calm.panel.studio-inspector', 'Resize inspector panel', 320, 240, 640);
export const STUDIO_LIST_RAIL_PANEL = spec('calm.panel.studio-list-rail', 'Resize list panel', 260, 180, 520);
export const NAV_RAIL_PANEL = spec('calm.panel.nav-rail', 'Resize navigation rail', 228, 180, 400);
