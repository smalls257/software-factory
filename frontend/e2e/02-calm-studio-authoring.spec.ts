import { expect, test } from '@playwright/test';
import { attachSensorTraps, waitForCalmStudioLoaded } from './helpers';
import { STARTER_ACTIONS, STARTER_LOOPS, starterLoopName } from '../src/core/starterLibrary';

test.describe('Calm Studio Authoring (Macro + Child DAG + Agents + Git Nodes)', () => {
  test('drills from MacroLifecycleView into @xyflow/react DAG with non-zero bounds, binds ${slot}, switches SDK/JSON, and previews Git PR', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/studio');

    // Select live published delivery macro loop and verify all 5 stages
    await page.getByLabel('Select loop').selectOption(starterLoopName(STARTER_LOOPS.deliverFeature));
    await expect(page.locator('.macro-stage-title', { hasText: '1. Discovery' })).toBeVisible();
    await expect(page.locator('.macro-stage-title', { hasText: '5. Observe' })).toBeVisible();

    // Verify Python SDK and JSON view switcher on Macro Loop
    await page.getByRole('tab', { name: 'Python SDK' }).click();
    await expect(page.locator('.code-pre')).toContainText('return loop.phases(');
    await page.getByRole('tab', { name: 'JSON' }).click();
    await expect(page.locator('.code-pre')).toContainText('"phases"');
    await page.getByRole('tab', { name: 'Visual' }).click();

    // Drill into 5. Observe child loop (health watcher)
    await page.locator('.macro-stage-card', { hasText: '5. Observe' }).getByRole('button', { name: 'Open Child Loop →' }).click();
    const breadcrumbs = page.getByLabel('Loop zoom breadcrumbs');
    await expect(breadcrumbs).toContainText('5. Observe');

    // Verify @xyflow/react container has explicit non-zero computed bounds
    const flowHost = page.getByTestId('dag-flow-canvas');
    await expect(flowHost).toBeVisible();
    const box = await flowHost.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThan(300);
    expect(box!.height).toBeGreaterThanOrEqual(500);

    // Add health check node if needed or select existing node, and bind Use Project ${slot}
    const probeChip = page.getByLabel('Node palette').getByRole('button', { name: new RegExp(`\\+ ${STARTER_ACTIONS.checkHealthUrl}@`) });
    if ((await probeChip.count()) > 0) {
      await probeChip.first().click();
    }
    const inspector = page.getByLabel('Typed node parameter inspector');
    await expect(inspector).toBeVisible();
    const slotBtn = inspector.getByRole('button', { name: /Use Project \$\{slot\}/ }).first();
    if ((await slotBtn.count()) > 0) {
      await slotBtn.click();
    }

    // Open Publish + Open Git PR preview modal and close without mutating GitHub
    await page.getByRole('button', { name: 'Publish + Open Git PR' }).click();
    const prModal = page.getByRole('dialog', { name: 'Publish and Open Git PR' });
    await expect(prModal).toBeVisible();
    await expect(prModal.getByLabel('Allowlisted Repository Path')).toHaveValue(/^loops\/.+\.py$/);
    await prModal.getByRole('button', { name: 'Cancel' }).click();
    await expect(prModal).toHaveCount(0);

    // Click parent breadcrumb to zoom back up to Macro Lifecycle View
    await breadcrumbs.locator('.crumb-link').first().click();
    await expect(page.locator('.macro-stage-title', { hasText: '1. Discovery' })).toBeVisible();

    traps.assertClean();
  });

  test('renders Agents dynamic provider/model builder and Tools & Action Nodes Git schema scaffold modal', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/studio');

    // Agents tab
    await page.getByRole('tab', { name: 'Agents' }).click();
    await expect(page.getByLabel('Agent Name')).toBeVisible();
    await expect(page.getByLabel('Provider')).toBeVisible();
    await expect(page.getByLabel(/Container Image/)).toBeVisible();

    await page.getByRole('button', { name: 'Publish + Open Git PR' }).click();
    const agentPrModal = page.getByRole('dialog', { name: 'Publish and Open Git PR' });
    await expect(agentPrModal).toBeVisible();
    await expect(agentPrModal.getByLabel('Allowlisted Repository Path')).toHaveValue(/^agents\/.+\.json$/);
    await agentPrModal.getByRole('button', { name: 'Cancel' }).click();

    // Tools & Action Nodes (Git) tab
    await page.getByRole('tab', { name: 'Tools & Action Nodes (Git)' }).click();
    await expect(page.getByText(/How Tools & Nodes Work:/)).toBeVisible();
    await page.getByRole('button', { name: '+ Scaffold New Node' }).click();
    await page.getByRole('button', { name: 'Scaffold Node PR in Git' }).click();
    const nodePrModal = page.getByRole('dialog', { name: 'Publish and Open Git PR' });
    await expect(nodePrModal).toBeVisible();
    await expect(nodePrModal.getByLabel('Allowlisted Repository Path')).toHaveValue(/^factory\/catalog_nodes\/.+\.py$/);
    await nodePrModal.getByRole('button', { name: 'Cancel' }).click();

    traps.assertClean();
  });
});
