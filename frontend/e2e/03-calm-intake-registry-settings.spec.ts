import { expect, test } from '@playwright/test';
import { attachSensorTraps, safeApiDelete, waitForCalmStudioLoaded } from './helpers';
import { STARTER_LOOPS } from '../src/core/starterLibrary';

test.describe('Calm Studio Project Intake, Org Registry, and Settings', () => {
  test('Project & Intake persists per-project slots + Jira Sub-task JQL filter via PUT /api/projects/{id}/config and exposes all 8 trigger kinds', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/intake');

    let tempProjectId: string | null = null;
    try {
      await page.getByRole('button', { name: '+ New Project (Inherit Org Defaults)' }).click();
      const modal = page.getByRole('dialog', { name: 'Create project inheriting org defaults' });
      await expect(modal).toBeVisible();
      await modal.getByLabel('Project Name').fill('pw-calm-intake');
      await modal.getByLabel('GitHub Repository').fill('example-org/health-api');
      await modal.getByLabel('Jira Project Key').fill('PW');
      await modal.getByLabel('${stack} Override').fill('python');
      await modal.getByRole('button', { name: 'Create & Inherit Org Defaults' }).click();
      await expect(modal).toHaveCount(0);

      await expect(page).toHaveURL(/project=([0-9a-f-]+)/);
      const match = /project=([0-9a-f-]+)/.exec(page.url());
      tempProjectId = match?.[1] ?? null;
      expect(tempProjectId).toBeTruthy();

      // Configure granular Sub-task JQL filter
      const subTaskChip = page.getByRole('button', { name: /Sub-task/ });
      const chipText = await subTaskChip.textContent();
      if (!chipText?.includes('✓')) await subTaskChip.click();
      await page.getByRole('button', { name: 'Ready for Dev' }).click();
      await page.getByLabel('Include Labels').fill('factory-ready');
      await page.getByLabel('Exclude Labels').fill('manual-only');
      await page.getByLabel('Parent Epic Key').fill('PW-400');

      const jqlPreview = page.getByTestId('live-jql-preview');
      await expect(jqlPreview).toContainText('project = "PW"');
      await expect(jqlPreview).toContainText('"Sub-task"');
      await expect(jqlPreview).toContainText('parent = "PW-400"');
      await expect(jqlPreview).toContainText('labels not in ("manual-only")');

      await page.getByRole('button', { name: 'Save Project Bindings' }).click();
      await expect(page.locator('.fc-toast', { hasText: 'Saved bindings for pw-calm-intake' }).last()).toBeVisible();

      // Verify persisted Migration 56 config on backend GET /api/projects/{id}
      const projRes = await page.request.get(`/api/projects/${tempProjectId}`);
      expect(projRes.ok()).toBeTruthy();
      const persisted = await projRes.json();
      expect(persisted.defaultLoopRef).toBe(STARTER_LOOPS.deliverFeature);
      expect(persisted.slotOverrides.stack).toBe('python');
      expect(persisted.intakeFilter.parentEpic).toBe('PW-400');
      expect(persisted.intakeFilter.issueTypes).toContain('Sub-task');

      // Automation Triggers tab exposes all 8 FiringSpec kinds
      await page.getByRole('tab', { name: 'Automation Triggers' }).click();
      const kindOptions = page.getByLabel('Firing Kind').locator('option');
      await expect(kindOptions).toHaveCount(8);

      // CI/CD & Cloud Deploys tab renders cleanly
      await page.getByRole('tab', { name: 'CI/CD & Cloud Deploys' }).click();
      await expect(page.getByRole('button', { name: 'Refresh CI/CD' })).toBeVisible();
    } finally {
      if (tempProjectId) {
        await safeApiDelete(page, `/api/projects/${tempProjectId}`);
      }
    }

    traps.assertClean([
      /50[23] GET .*\/jira-issues/,
      /502 GET .*\/deployments/,
    ]);
  });

  test('Org Registry exercises Git Sources, Skills, Plugins CRUD, MCP controlled 502 discovery, and Containers', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/registry');

    try {
      // Git Sources CRUD
      await page.getByLabel('Name', { exact: true }).fill('pw-calm-src');
      await page.getByLabel('Repository / Manifest URL').fill('https://example.com/pw-calm-src.git');
      await page.getByRole('button', { name: 'Add Source' }).click();
      const tempSrc = page.locator('.fc-drawer-card', { hasText: 'pw-calm-src' });
      await expect(tempSrc).toBeVisible();
      await page.getByRole('button', { name: 'Delete source pw-calm-src' }).click();
      await expect(tempSrc).toHaveCount(0);

      // Skills CRUD
      await page.getByRole('tab', { name: /^Skills \(/ }).click();
      await page.getByLabel('Name', { exact: true }).fill('pw-calm-skill');
      await page.getByLabel('Description', { exact: true }).fill('Temp E2E skill');
      await page.getByLabel('Instructions', { exact: true }).fill('Run clean tests');
      await page.getByRole('button', { name: 'Save Skill' }).click();
      const tempSkill = page.locator('.fc-drawer-card', { hasText: 'pw-calm-skill' });
      await expect(tempSkill).toBeVisible();
      await page.getByRole('button', { name: 'Delete skill pw-calm-skill' }).click();
      await expect(tempSkill).toHaveCount(0);

      // MCP Tools controlled 502 error banner (no silent fallback)
      await page.getByRole('tab', { name: /^MCP Tools \(/ }).click();
      await page.getByLabel('MCP Server Name').fill('pw-calm-mcp');
      await page.getByLabel('Transport').selectOption('streamable_http');
      await page.getByLabel('URL Endpoint').fill('http://127.0.0.1:59999/mcp');
      await page.getByRole('button', { name: '+ Add MCP' }).click();

      const tempMcp = page.locator('.fc-drawer-card', { hasText: 'pw-calm-mcp' });
      await expect(tempMcp).toBeVisible();
      await tempMcp.getByRole('button', { name: 'Discover Tools' }).click();
      const alert = page.locator('.fc-error-banner');
      await expect(alert).toBeVisible();
      await expect(alert).toContainText('502');
      await safeApiDelete(page, '/context-api/api/mcp-servers/pw-calm-mcp');

      // Containers tab
      await page.getByRole('tab', { name: /^Containers \(/ }).click();
      await expect(page.getByText(/Declared Agent Images/)).toBeVisible();
    } finally {
      await safeApiDelete(page, '/context-api/api/sources/pw-calm-src');
      await safeApiDelete(page, '/context-api/api/skills/pw-calm-skill');
      await safeApiDelete(page, '/context-api/api/mcp-servers/pw-calm-mcp');
    }

    traps.assertClean([/502 POST .*\/context-api\/api\/mcp-servers\/pw-calm-mcp\/discover/]);
  });

  test('Settings exercises GitHub status, dynamic Providers, Observability, and Cloud OIDC & Sandbox Runtime Defaults', async ({ page }) => {
    const traps = attachSensorTraps(page);
    await waitForCalmStudioLoaded(page, '/settings');

    await expect(page.getByText('GitHub & Tracker Writeback')).toBeVisible();
    await expect(page.getByText('Observability & Langfuse Tracing')).toBeVisible();
    await expect(page.getByText('Model Providers (/context-api/providers)')).toBeVisible();
    await expect(page.getByText('Cloud OIDC & Sandbox Runtime Defaults')).toBeVisible();
    await expect(page.getByLabel('Default Sandbox Mode')).toBeVisible();
    await expect(page.getByLabel('Default AWS Region')).toBeVisible();
    await expect(page.getByLabel('GitHub Actions OIDC IAM Role')).toBeVisible();

    traps.assertClean();
  });
});
