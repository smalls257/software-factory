// Scenes 07-13 and 20: Studio loops, canvas, Python view, state fields, agents, tools (read-only).
export async function captureStudioScenes(ctx) {
  await captureMacroAndCanvas(ctx);
  await captureCodeAndStateFields(ctx);
  await captureAgentsAndTools(ctx);
  await captureDarkTheme(ctx);
}

async function captureMacroAndCanvas({ page, expect, snap, open }) {
  await open('/studio');
  await page.getByRole('button', { name: 'Collapse navigation' }).click();
  await expect(page.locator('.macro-stage-title', { hasText: '1. Discovery' })).toBeVisible();
  await snap({
    file: '07-studio-macro-pipeline.png',
    title: 'Studio: Macro Lifecycle View with the Navigation Rail Collapsed',
    caption: 'A macro loop lays out its stages left to right. The « button collapsed the left rail to make room, and the side panels can be resized by dragging their edges.',
    workspace: 'studio',
  }, { height: 1000 });

  await chooseLoop(page, 'build_feature');
  await expect(page.locator('.dag-rf-node').first()).toBeVisible({ timeout: 15_000 });
  await page.locator('.react-flow__controls-fitview').click();
  await snap({
    file: '08-studio-loop-canvas.png',
    title: 'Studio Loop Canvas: Top-Down Flowchart with Failure Routes on Each Card',
    caption: 'Steps flow from top to bottom. Each node card lists where a failure goes ("on error → …"), and one condition chip sits above each step it leads into.',
    workspace: 'studio',
  }, { height: 1500 });

  await page.getByRole('button', { name: 'Show failure lines' }).click();
  await page.getByText('Line key', { exact: true }).click();
  await snap({
    file: '08b-studio-failure-lines-and-key.png',
    title: 'Failure Lines Shown, with the Line Key Open',
    caption: 'Show failure lines draws the failure routes. The Line key explains grey (after success), red (on failure), amber (when a state field matches) and dashed (loops back to an earlier step). Scrolling pans the canvas; Auto-arrange tidies the layout.',
    workspace: 'studio',
  }, { height: 1500 });
  await page.getByRole('button', { name: 'Hide failure lines' }).click();
}

async function captureCodeAndStateFields({ page, expect, snap }) {
  await page.getByRole('tab', { name: 'Python SDK' }).click();
  await expect(page.locator('.code-pre')).toContainText('@loop');
  await snap({
    file: '09-studio-python-sdk.png',
    title: 'Python View of a Loop',
    caption: 'The Python SDK tab shows the same loop as code. Publish to Registry and Publish + Open Git PR are not pressed in this capture because they save a new version first.',
    workspace: 'studio',
  }, { height: 1000 });
  await page.getByRole('tab', { name: 'Visual' }).click();

  await page.getByRole('button', { name: /^State Fields \(/ }).click();
  const drawer = page.getByLabel('Registered state fields');
  await expect(drawer).toBeVisible();
  await snap({
    file: '10-studio-state-fields-drawer.png',
    title: 'State Fields Drawer',
    caption: 'Every field a node may read or write is registered here with a type and a description, so unknown-field mistakes are caught before a run.',
    workspace: 'studio',
  }, { height: 1100 });
  await drawer.getByRole('button', { name: 'Close state fields' }).click();
}

async function captureAgentsAndTools({ page, expect, snap }) {
  await page.getByRole('tab', { name: 'Agents' }).click();
  await page.getByLabel('Org agents list').getByRole('button', { name: /^coder/ }).click();
  await expect(page.getByLabel('Provider', { exact: true })).toBeVisible();
  await snap({
    file: '11-studio-agent-builder.png',
    title: 'Agent Builder with Info Tips',
    caption: 'An agent defines its provider, model, workspace access, retries, read-only paths and output contract. Small i tips explain the less obvious headings.',
    workspace: 'studio',
  }, { height: 1300 });

  await page.getByRole('button', { name: 'Preview Compiled Context' }).click();
  await expect(page.getByLabel('Compiled context preview')).toBeVisible();
  await snap({
    file: '12-studio-context-preview.png',
    title: 'Preview Compiled Context Drawer',
    caption: 'The drawer holds the runtime profile and the inputs for a dry-run context preview. The Compile button is not pressed in this capture.',
    workspace: 'studio',
  }, { height: 1100 });
  await page.getByRole('button', { name: 'Close context preview' }).click();

  await page.getByRole('tab', { name: 'Tools & Action Nodes (Git)' }).click();
  await page.getByLabel('Catalog nodes list').getByRole('button', { name: /^check_health_url/ }).click();
  await snap({
    file: '13-studio-tools-action-nodes.png',
    title: 'Tools and Action Nodes Catalog',
    caption: 'Each catalog node names the Git function it runs, the state fields it reads and writes, and what happens when a gate cannot decide.',
    workspace: 'studio',
  }, { height: 1100 });
}

async function captureDarkTheme({ page, expect, snap }) {
  await page.getByRole('button', { name: 'Expand navigation' }).click();
  await page.getByRole('tab', { name: 'Loops (Macro & Child)' }).click();
  await chooseLoop(page, 'build_feature');
  await expect(page.locator('.dag-rf-node').first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole('button', { name: 'Dark Mode' }).click();
  await expect(page.locator('[data-theme="dark"]').first()).toBeVisible();
  await snap({
    file: '20-studio-dark-theme.png',
    title: 'Dark Theme',
    caption: 'Dark Mode in the left rail switches the whole app to a low-glare palette. The choice is remembered in this browser only.',
    workspace: 'studio',
  }, { height: 1200 });
  await page.getByRole('button', { name: 'Light Mode' }).click();
}

// The loop picker is a ChoiceSelect: open it, then pick the option whose label starts with the name.
async function chooseLoop(page, name) {
  await page.getByRole('button', { name: 'Select loop' }).click();
  await page.getByRole('listbox', { name: 'Select loop' })
    .getByRole('option', { name: new RegExp(`^${name}\\b`) }).first().click();
}
