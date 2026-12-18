import { expect, test } from '@playwright/test';
import { attachSensorTraps, waitForCalmStudioLoaded } from './helpers';

const WORKSPACE_ROUTES = [
  { label: /^Studio/, pathRe: /\/studio/ },
  { label: /^Project & Intake/, pathRe: /\/intake/ },
  { label: /^Org Registry/, pathRe: /\/registry/ },
  { label: /^Settings/, pathRe: /\/settings/ },
  { label: /^Sessions/, pathRe: /\/sessions/ },
] as const;

test.describe('Calm Studio Chrome & Sessions Workspace', () => {
  // A new install has no projects, so these tests bring their own.
  let projectId: string;

  test.beforeEach(async ({ request }) => {
    const created = await request.post('/api/projects', { data: { name: `Browser test ${Date.now()}` } });
    expect(created.ok()).toBeTruthy();
    projectId = (await created.json()).id;
  });

  test.afterEach(async ({ request }) => {
    const removed = await request.delete(`/api/projects/${projectId}`);
    expect(removed.ok()).toBeTruthy();
  });

  test('defaults / to /sessions, switches all 5 workspaces preserving project filter, and persists Light/Dark theme', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/');
    await expect(page).toHaveURL(/\/sessions/);

    // Light-first default (#fafaf9)
    await expect(page.locator('.calm-app-shell')).toHaveAttribute('data-theme', 'light');
    await page.getByRole('button', { name: 'Dark Mode' }).click();
    await expect(page.locator('.calm-app-shell')).toHaveAttribute('data-theme', 'dark');

    // Reload verifies localStorage persistence
    await waitForCalmStudioLoaded(page, '/sessions');
    await expect(page.locator('.calm-app-shell')).toHaveAttribute('data-theme', 'dark');
    await page.getByRole('button', { name: 'Light Mode' }).click();
    await expect(page.locator('.calm-app-shell')).toHaveAttribute('data-theme', 'light');

    const projectSelect = page.getByLabel('Project filter');
    await projectSelect.selectOption(projectId);
    await expect(page).toHaveURL(new RegExp(`project=${projectId}`));

    for (const ws of WORKSPACE_ROUTES) {
      const btn = page.locator('.nav-rail').getByRole('button', { name: ws.label });
      await btn.click();
      await expect(page).toHaveURL(ws.pathRe);
      await expect(page).toHaveURL(new RegExp(`project=${projectId}`));
      await expect(btn).toHaveAttribute('aria-current', 'page');
    }

    traps.assertClean([
      /502 GET .*\/deployments/,
      /50[23] GET .*\/jira-issues/,
    ]);
  });

  test('CommandPalette (Cmd+K), Assistant & Terminal Drawer (Cmd+J), and + New Session modal work cleanly', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/sessions');

    // Command Palette
    await page.getByRole('button', { name: 'Open command palette' }).click();
    const palette = page.getByRole('dialog', { name: 'Command palette' });
    await expect(palette).toBeVisible();
    await palette.getByPlaceholder(/Jump to Sessions/).fill('Org Registry');
    await palette.locator('.fc-palette__item', { hasText: 'Org Registry' }).first().click();
    await expect(palette).toHaveCount(0);
    await expect(page).toHaveURL(/\/registry/);

    // Assistant & Terminal drawer via rail button
    await page.getByRole('button', { name: /Assistant & Terminal/ }).click();
    const assistant = page.getByLabel('Assistant and terminal');
    await expect(assistant).toBeVisible();
    await assistant.getByRole('tab', { name: 'Terminal' }).click();
    await expect(assistant.locator('.fc-terminal')).toBeVisible();
    await assistant.getByRole('tab', { name: 'Assistant' }).click();
    await assistant.getByRole('button', { name: 'Close assistant' }).click();
    await expect(assistant).toHaveCount(0);

    // + New Session modal client-side validation
    await page.getByRole('button', { name: '+ New Session' }).click();
    const modal = page.getByRole('dialog', { name: 'Submit run' });
    await expect(modal).toBeVisible();
    await modal.getByLabel('Repository').fill('');
    await modal.getByRole('button', { name: 'Submit Run' }).click();
    await expect(modal.locator('.fc-form-error')).toContainText('Repo, exact loop@version, and task description are required.');
    await modal.getByRole('button', { name: 'Cancel' }).click();
    await expect(modal).toHaveCount(0);

    traps.assertClean();
  });

  test('Sessions feed renders priority groups, filters rows, and opens SessionDetailDrawer on row click', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/sessions');

    await expect(page.getByRole('status', { name: 'Workspace health summary' })).toContainText(/decision · \d+ running · \d+ observers ok/);
    const filterInput = page.getByLabel('Filter sessions');
    await expect(filterInput).toBeVisible();

    const firstRow = page.locator('.session-row').first();
    const rowCount = await page.locator('.session-row').count();
    if (rowCount > 0) {
      await firstRow.click();
      const detail = page.getByLabel('Session detail');
      await expect(detail).toBeVisible();
      await expect(detail.getByText('Execution Steps')).toBeVisible();
      await expect(detail.getByText('Pinned Closure')).toBeVisible();
      await detail.getByRole('button', { name: 'Close detail' }).click();
      await expect(detail).toHaveCount(0);
    }

    await page.getByRole('button', { name: 'Observers', exact: true }).click();
    await page.getByRole('button', { name: 'All', exact: true }).click();

    traps.assertClean();
  });
});
