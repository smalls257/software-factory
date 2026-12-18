import { expect, test, type Page } from '@playwright/test';
import { attachSensorTraps, waitForCalmStudioLoaded } from './helpers';
import { E2E_BASE_URL } from './stackIdentity';
import { E2E_GITHUB_OWNER, LIVE_REPOS_SKIP_REASON } from './liveRepos';
import { STARTER_ACTIONS, STARTER_LOOPS } from '../src/core/starterLibrary';

interface AgentsMdPrRecord {
  repo: string;
  prUrl: string;
  prNumber: number | null;
}

interface PlatformSettingsSnapshot {
  writebackEnabled: boolean;
  cloudRegion: string;
  oidcRoleArn: string;
  defaultSandboxMode: 'Docker' | 'Codespaces';
}

interface ObservabilitySnapshot {
  log_level: string;
  log_format: string;
  log_to_file: boolean;
  log_file_path: string;
  log_retention_days: number;
  langfuse_enabled: boolean;
  langfuse_base_url: string;
  langfuse_public_key_secret: string;
  langfuse_secret_key_secret: string;
}

interface HarnessE2eCleanupLedger {
  tempProjectId: string | null;
  tempProjectName: string;
  openedAgentsMdPrs: AgentsMdPrRecord[];
  tempTriggerIds: string[];
  tempMemoryIds: string[];
  tempSkillNames: string[];
  initialPlatform: PlatformSettingsSnapshot | null;
  initialObservability: ObservabilitySnapshot | null;
  langfuseVerifiedHealthy: boolean;
  coderDefinitionSnapshot: Record<string, unknown> | null;
}

const TARGET_REPO = `${E2E_GITHUB_OWNER}/uat-golden-api`;
const TEMP_PROJECT_NAME = 'pw-wave3-harness-uat';
const TEMP_SKILL_NAME = 'pw-wave3-curated-skill';

test.describe('Calm Studio Wave 3 Full-Stack Harness Engineer Swarm E2E', () => {
  test.skip(!E2E_GITHUB_OWNER, LIVE_REPOS_SKIP_REASON);
  test('exercises live Langfuse OTel spans, durable settings, Studio dirty draft + pin dry-run + non-destructive coder save + context compile, AGENTS.md PR, before_start trigger rejection, memory/skill curation, Cmd+K deep jump, Copilot, and live observer replay', async ({
    page,
  }) => {
    test.setTimeout(210_000);
    const traps = attachSensorTraps(page);
    const ledger: HarnessE2eCleanupLedger = {
      tempProjectId: null,
      tempProjectName: TEMP_PROJECT_NAME,
      openedAgentsMdPrs: [],
      tempTriggerIds: [],
      tempMemoryIds: [],
      tempSkillNames: [TEMP_SKILL_NAME],
      initialPlatform: await fetchJsonSnapshot<PlatformSettingsSnapshot>('/api/settings/platform'),
      initialObservability: await fetchJsonSnapshot<ObservabilitySnapshot>(
        '/context-api/api/platform-settings/observability',
      ),
      langfuseVerifiedHealthy: false,
      coderDefinitionSnapshot: await fetchJsonSnapshot<Record<string, unknown>>(
        '/context-api/agent-definitions/coder',
      ),
    };

    try {
      await createTempProjectAndExerciseGuardrailsAndTriggers(page, ledger);
      await exerciseLiveLangfuseAndDurableSettings(page, ledger);
      await exerciseStudioDraftPersistenceDryRunPinAgentsAndContextPreview(page, ledger);
      await exerciseRegistryMemoriesAndSkillsCurator(page, ledger);
      await exerciseCommandPaletteAgentJumpAndWorkbenchCopilot(page);
      await exerciseLiveObserverTraceFleetPulseHistoryCyclesAndReplay(page, ledger);
    } finally {
      await cleanupHarnessArtifacts(ledger);
    }

    traps.assertClean([
      /502 GET .*\/deployments/,
      /50[023] GET .*\/jira-issues/,
    ]);
  });
});

async function createTempProjectAndExerciseGuardrailsAndTriggers(
  page: Page,
  ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  await waitForCalmStudioLoaded(page, '/intake');

  await page.getByRole('button', { name: '+ New Project (Inherit Org Defaults)' }).click();
  const modal = page.getByRole('dialog', { name: 'Create project inheriting org defaults' });
  await expect(modal).toBeVisible();
  await modal.getByLabel('Project Name').fill(TEMP_PROJECT_NAME);
  await modal.getByLabel('GitHub Repository').fill(TARGET_REPO);
  await modal.getByLabel('Jira Project Key').fill('W3UAT');
  await modal.getByLabel('${stack} Override').fill('python');
  await modal.getByRole('button', { name: 'Create & Inherit Org Defaults' }).click();
  await expect(modal).toHaveCount(0);

  await expect(page).toHaveURL(/project=([0-9a-f-]+)/);
  ledger.tempProjectId = /project=([0-9a-f-]+)/.exec(page.url())?.[1] ?? null;
  expect(ledger.tempProjectId).toBeTruthy();

  await exerciseAgentsMdGuardrailStudio(page, ledger);
  await exerciseBeforeStartTriggerRejectionLedger(page, ledger);
}

async function exerciseAgentsMdGuardrailStudio(
  page: Page,
  ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  const reposPanel = page.getByLabel('Attached project repositories');
  const treeWait = page.waitForResponse(
    (res) => res.url().includes(`/api/github/${E2E_GITHUB_OWNER}/uat-golden-api/tree`) && res.ok(),
  );
  const docWait = page.waitForResponse(
    (res) => res.url().includes(`/api/github/${E2E_GITHUB_OWNER}/uat-golden-api/agents-md`) && res.ok(),
  );

  await reposPanel
    .getByRole('button', { name: `Edit AGENTS.md guardrails for ${TARGET_REPO}` })
    .click();
  await Promise.all([treeWait, docWait]);

  const dialog = page.getByRole('dialog', { name: `AGENTS.md Guardrail Studio for ${TARGET_REPO}` });
  await expect(dialog).toBeVisible();

  const dirOptions = dialog.getByLabel('Repository Directory').locator('option');
  expect(await dirOptions.count()).toBeGreaterThan(1);

  const editor = dialog.getByLabel('Markdown Guardrail Rules');
  const existingMd = await editor.inputValue();
  expect(existingMd.trim().length).toBeGreaterThan(10);

  await editor.fill(`${existingMd.trimEnd()}\n\n<!-- wave3-harness-guardrail-uat -->\n`);
  const prWait = page.waitForResponse(
    (res) =>
      res.url().includes(`/api/github/${E2E_GITHUB_OWNER}/uat-golden-api/agents-md-pr`) &&
      res.request().method() === 'POST',
    { timeout: 35_000 },
  );
  await dialog.getByRole('button', { name: 'Open AGENTS.md PR' }).click();
  const prRes = await prWait;
  expect(prRes.ok(), `Expected 200 opening AGENTS.md PR, got ${prRes.status()}`).toBeTruthy();
  const { prUrl } = (await prRes.json()) as { prUrl: string };
  const prMatch = /\/pull\/(\d+)/.exec(prUrl);
  ledger.openedAgentsMdPrs.push({
    repo: TARGET_REPO,
    prUrl,
    prNumber: prMatch ? Number(prMatch[1]) : null,
  });

  await expect(dialog.getByText('Opened Guardrail PR:')).toBeVisible();
  await expect(dialog.locator(`a[href="${prUrl}"]`)).toBeVisible();
  await dialog.getByRole('button', { name: 'Close AGENTS.md studio' }).click();
  await expect(dialog).toHaveCount(0);
}

async function exerciseBeforeStartTriggerRejectionLedger(
  page: Page,
  ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  await page.getByRole('tab', { name: 'Automation Triggers' }).click();

  await page.getByLabel('Trigger Name').fill('pw-wave3-before-start-gate');
  await page.getByLabel('Firing Kind').selectOption('manual');
  await page.getByLabel('Target Loop (name@version)').fill(STARTER_LOOPS.watchHealth);
  await page.getByLabel('Repository').fill('observer/none');
  await page.getByLabel('Approval policy').selectOption('before_start');

  const createWait = page.waitForResponse(
    (res) => res.url().includes('/triggers') && res.request().method() === 'POST',
  );
  await page.getByRole('button', { name: '+ Create Trigger' }).click();
  const createRes = await createWait;
  expect(createRes.ok()).toBeTruthy();
  const createdTrigger = (await createRes.json()) as { id: string };
  ledger.tempTriggerIds.push(createdTrigger.id);

  const row = page.locator('tr', { hasText: 'pw-wave3-before-start-gate' });
  await expect(row).toBeVisible();

  const fireWait = page.waitForResponse(
    (res) => res.url().includes(`/api/triggers/${createdTrigger.id}/fire`) && res.request().method() === 'POST',
  );
  await row.getByRole('button', { name: 'Fire Now' }).click();
  expect((await fireWait).ok()).toBeTruthy();

  await row.getByRole('button', { name: 'Firings' }).click();
  const firingLedger = page.getByLabel(`Firing ledger ${createdTrigger.id}`);
  await expect(firingLedger).toBeVisible();
  await expect(firingLedger.locator('.pill', { hasText: 'awaiting_approval' })).toBeVisible();

  const rejectWait = page.waitForResponse(
    (res) =>
      res.url().includes(`/api/triggers/${createdTrigger.id}/firings/`) &&
      res.url().endsWith('/reject') &&
      res.request().method() === 'POST',
  );
  await firingLedger.getByRole('button', { name: 'Reject' }).click();
  expect((await rejectWait).ok()).toBeTruthy();
  await expect(firingLedger.locator('.pill', { hasText: 'rejected' })).toBeVisible();

  await row.getByRole('button', { name: 'Delete' }).click();
  await expect(row).toHaveCount(0);
}

async function exerciseLiveLangfuseAndDurableSettings(
  page: Page,
  ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  await waitForCalmStudioLoaded(page, `/settings?project=${ledger.tempProjectId!}`);

  // 1. Live Langfuse health test + enable OTel spans
  const testLfWait = page.waitForResponse(
    (res) =>
      res.url().includes('/context-api/api/platform-settings/observability/test-langfuse') &&
      res.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Test Langfuse' }).click();
  const testLfRes = await testLfWait;
  expect(testLfRes.ok()).toBeTruthy();
  const obsCard = page.locator('form.calm-card', { hasText: 'Observability & Langfuse Tracing' });
  await expect(obsCard.locator('.pill--ok', { hasText: 'Connected' })).toBeVisible();

  const otelCheckbox = page.getByRole('checkbox', { name: 'Enable Langfuse OTel spans' });
  if (!(await otelCheckbox.isChecked())) {
    await otelCheckbox.check();
  }
  const saveObsWait = page.waitForResponse(
    (res) =>
      res.url().includes('/context-api/api/platform-settings/observability') &&
      res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Save Settings' }).click();
  expect((await saveObsWait).ok()).toBeTruthy();
  await expect(
    page.locator('.fc-toast', { hasText: 'Observability settings saved' }).last(),
  ).toBeVisible();
  ledger.langfuseVerifiedHealthy = true;

  // 2. Durable platform settings (writeback toggle + AWS region) across full page reload
  const initialPlatform = ledger.initialPlatform ?? {
    writebackEnabled: true,
    cloudRegion: 'us-east-1',
    oidcRoleArn: '',
    defaultSandboxMode: 'Docker' as const,
  };
  const writebackBtn = page.getByRole('button', {
    name: /Enabled \(Comment \+ Link PR\)|Disabled/,
  });
  const wasWritebackEnabled = ((await writebackBtn.textContent()) ?? '').includes('Enabled');
  const expectedToggledWriteback = !wasWritebackEnabled;

  const wbPutWait = page.waitForResponse(
    (res) => res.url().includes('/api/settings/platform') && res.request().method() === 'PUT',
  );
  await writebackBtn.click();
  expect((await wbPutWait).ok()).toBeTruthy();

  const mutatedRegion = initialPlatform.cloudRegion === 'eu-west-1' ? 'ap-northeast-1' : 'eu-west-1';
  await page.getByLabel('Default AWS Region').fill(mutatedRegion);
  const regionPutWait = page.waitForResponse(
    (res) => res.url().includes('/api/settings/platform') && res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Save Runtime Defaults' }).click();
  expect((await regionPutWait).ok()).toBeTruthy();
  await expect(page.locator('.fc-toast', { hasText: 'Platform settings saved' }).last()).toBeVisible();

  await waitForCalmStudioLoaded(page, `/settings?project=${ledger.tempProjectId!}`);
  await expect(page.getByLabel('Default AWS Region')).toHaveValue(mutatedRegion);
  await expect(
    page.getByRole('button', {
      name: expectedToggledWriteback ? 'Enabled (Comment + Link PR)' : 'Disabled',
    }),
  ).toBeVisible();

  const persistedRes = await page.request.get('/api/settings/platform');
  expect(persistedRes.ok()).toBeTruthy();
  const persisted = (await persistedRes.json()) as PlatformSettingsSnapshot;
  expect(persisted.cloudRegion).toBe(mutatedRegion);
  expect(persisted.writebackEnabled).toBe(expectedToggledWriteback);

  // Restore original platform settings immediately via UI
  if (persisted.writebackEnabled !== initialPlatform.writebackEnabled) {
    const restoreWb = page.waitForResponse(
      (res) => res.url().includes('/api/settings/platform') && res.request().method() === 'PUT',
    );
    await page
      .getByRole('button', {
        name: expectedToggledWriteback ? 'Enabled (Comment + Link PR)' : 'Disabled',
      })
      .click();
    expect((await restoreWb).ok()).toBeTruthy();
  }
  await page.getByLabel('Default AWS Region').fill(initialPlatform.cloudRegion);
  const restoreRegion = page.waitForResponse(
    (res) => res.url().includes('/api/settings/platform') && res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Save Runtime Defaults' }).click();
  expect((await restoreRegion).ok()).toBeTruthy();
}

async function exerciseStudioDraftPersistenceDryRunPinAgentsAndContextPreview(
  page: Page,
  _ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  await page.locator('.nav-rail').getByRole('button', { name: /^Studio/ }).click();
  await expect(page).toHaveURL(/\/studio/);

  // 1. Dirty loop description draft survives tab switch to Agents and back to Loops
  const descInput = page.getByLabel('Loop description');
  await expect(descInput).toBeVisible();
  const dirtyDescription = 'Wave 3 dirty draft description surviving Studio tab switches';
  await descInput.fill(dirtyDescription);
  await expect(page.locator('.pill--warn', { hasText: 'Unsaved draft' })).toBeVisible();

  await page.getByRole('tab', { name: 'Agents' }).click();
  await expect(page.getByLabel('Org agents list')).toBeVisible();
  await page.getByRole('tab', { name: 'Loops (Macro & Child)' }).click();
  await expect(page.getByLabel('Loop description')).toHaveValue(dirtyDescription);
  await expect(page.locator('.pill--warn', { hasText: 'Unsaved draft' })).toBeVisible();

  // 2. Validate Pin dry-run (POST /context-api/pins?dry_run=true) without writing a DB pin row
  const dryRunWait = page.waitForResponse(
    (res) => res.url().includes('/context-api/pins?dry_run=true') && res.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Validate Pin' }).click();
  const dryRunRes = await dryRunWait;
  expect(dryRunRes.ok()).toBeTruthy();
  const dryPinBody = (await dryRunRes.json()) as { id: string; content_hash: string; dry_run?: boolean };
  expect(dryPinBody.content_hash.length).toBeGreaterThanOrEqual(12);
  await expect(page.getByText(/✓ Validated closure hash/)).toBeVisible();

  const verifyNotPersisted = await fetch(`${E2E_BASE_URL}/context-api/pins/${dryPinBody.id}`);
  expect(verifyNotPersisted.status).toBe(404);

  // 3. State Fields drawer renders registered state fields
  await page.getByRole('button', { name: /^State Fields \(/ }).click();
  const stateDrawer = page.getByLabel('Registered state fields');
  await expect(stateDrawer).toBeVisible();
  await expect(stateDrawer.locator('strong.mono', { hasText: 'error' }).first()).toBeVisible();
  await stateDrawer.getByRole('button', { name: 'Close state fields' }).click();
  await expect(stateDrawer).toHaveCount(0);

  // 4. Non-destructive coder agent inspection & save + Context Compiler Preview
  await page.getByRole('tab', { name: 'Agents' }).click();
  const agentsRail = page.getByLabel('Org agents list');
  const coderChip = agentsRail.getByRole('button', { name: /^coder@1/ });
  await expect(coderChip).toBeVisible();
  await coderChip.click();

  await expect(coderChip).toContainText('scoped-rw');
  await expect(page.getByRole('button', { name: 'Read-Only Observer' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Read \/ Write \(protected: tests\/\)/ })).toBeVisible();

  const saveCoderWait = page.waitForResponse(
    (res) => res.url().includes('/context-api/agent-definitions') && res.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Publish to Registry' }).click();
  expect((await saveCoderWait).ok()).toBeTruthy();

  const coderRes = await page.request.get('/context-api/agent-definitions/coder');
  expect(coderRes.ok()).toBeTruthy();
  const coderDef = (await coderRes.json()) as {
    execution_environment: { readonly: unknown; unix_user?: string };
    model_binding: { provider_id?: string };
    skills: { pi_extension?: string };
  };
  expect(coderDef.execution_environment.readonly).toEqual(['tests/']);
  expect(coderDef.model_binding.provider_id).toBeTruthy();
  expect(coderDef.execution_environment.unix_user).toBe('agent-coder');
  expect(coderDef.skills.pi_extension).toBe('factory/extensions/src/coder.ts');

  // 5. Live Context Compiler Preview (/context-api/context/compile)
  await page.getByRole('button', { name: 'Preview Compiled Context' }).click();
  const previewDrawer = page.getByLabel('Compiled context preview');
  await expect(previewDrawer).toBeVisible();

  const compileWait = page.waitForResponse(
    (res) => res.url().includes('/context-api/context/compile') && res.request().method() === 'POST',
    { timeout: 20_000 },
  );
  await previewDrawer.getByRole('button', { name: 'Compile Context Preview' }).click();
  const compileRes = await compileWait;
  expect(compileRes.ok()).toBeTruthy();
  const compiledBody = (await compileRes.json()) as {
    metadata: { tokens_used: number; tokens_budget: number };
  };
  await expect(previewDrawer).toContainText(
    `${compiledBody.metadata.tokens_used} / ${compiledBody.metadata.tokens_budget}`,
  );
  await previewDrawer.getByRole('button', { name: 'Close context preview' }).click();
  await expect(previewDrawer).toHaveCount(0);
}

async function exerciseRegistryMemoriesAndSkillsCurator(
  page: Page,
  ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  await page.locator('.nav-rail').getByRole('button', { name: /^Org Registry/ }).click();
  await expect(page).toHaveURL(/\/registry/);

  // 1. Memories tab: Pin -> Search -> Update confidence -> Prune
  await page.getByRole('tab', { name: /^Memories \(/ }).click();
  const uniqueMemoryText = 'Wave3 harness memory curation invariant token-w3mem99';
  await page.getByLabel('Memory Content').fill(uniqueMemoryText);
  await page.getByLabel('Type', { exact: true }).selectOption('lesson');
  await page.getByLabel('Scope', { exact: true }).selectOption('org');
  await page.getByLabel('Scope ID').fill('global');
  await page.getByLabel('Confidence', { exact: true }).fill('0.85');

  const pinWait = page.waitForResponse(
    (res) =>
      res.url().endsWith('/context-api/memories') && res.request().method() === 'POST',
  );
  await page.getByRole('button', { name: '+ Pin Memory' }).click();
  const pinRes = await pinWait;
  expect(pinRes.ok()).toBeTruthy();
  const createdMem = (await pinRes.json()) as { id: string };
  ledger.tempMemoryIds.push(createdMem.id);

  await page.getByLabel('Semantic Memory Query').fill(uniqueMemoryText);
  const searchWait = page.waitForResponse(
    (res) => res.url().includes('/context-api/memories/search') && res.request().method() === 'POST',
  );
  await page.getByRole('button', { name: 'Search Memories' }).click();
  expect((await searchWait).ok()).toBeTruthy();

  const memTextarea = page.getByLabel(`Content for memory ${createdMem.id}`);
  await expect(memTextarea).toHaveValue(uniqueMemoryText);

  const confInput = page.getByLabel(`Confidence for memory ${createdMem.id}`);
  await confInput.fill('0.95');
  const memCard = memTextarea.locator('..');
  const updateWait = page.waitForResponse(
    (res) =>
      res.url().includes(`/context-api/memories/${createdMem.id}`) &&
      res.request().method() === 'PUT',
  );
  await memCard.getByRole('button', { name: 'Save' }).click();
  const updateRes = await updateWait;
  expect(updateRes.ok()).toBeTruthy();
  await expect(page.locator('.fc-toast', { hasText: 'Memory updated' }).last()).toBeVisible();

  const deleteWait = page.waitForResponse(
    (res) =>
      res.url().includes(`/context-api/memories/${createdMem.id}`) &&
      res.request().method() === 'DELETE',
  );
  await memCard.getByRole('button', { name: 'Prune' }).click();
  expect((await deleteWait).ok()).toBeTruthy();
  await expect(memTextarea).toHaveCount(0);

  // 2. Skills tab: Create -> Inspect / Edit (PUT) -> Verify updated preview -> Delete
  await page.getByRole('tab', { name: /^Skills \(/ }).click();
  await page.getByLabel('Name', { exact: true }).fill(TEMP_SKILL_NAME);
  await page.getByLabel('Description', { exact: true }).fill('Wave 3 temporary skill');
  await page.getByLabel('Instructions', { exact: true }).fill('Initial skill instructions v1.');
  await page.getByRole('button', { name: 'Save Skill' }).click();

  const skillCard = page.locator('.fc-drawer-card', { hasText: TEMP_SKILL_NAME });
  await expect(skillCard).toBeVisible();

  await skillCard.getByRole('button', { name: 'Inspect / Edit' }).click();
  await skillCard.getByLabel('Edit Instructions').fill('Updated skill instructions via PUT v2.');
  const putSkillWait = page.waitForResponse(
    (res) =>
      res.url().includes(`/context-api/api/skills/${TEMP_SKILL_NAME}`) &&
      res.request().method() === 'PUT',
  );
  await skillCard.getByRole('button', { name: 'Save Changes' }).click();
  expect((await putSkillWait).ok()).toBeTruthy();
  await expect(skillCard).toContainText('Updated skill instructions via PUT v2.');

  await page.getByRole('button', { name: `Delete skill ${TEMP_SKILL_NAME}` }).click();
  await expect(skillCard).toHaveCount(0);
}

async function exerciseCommandPaletteAgentJumpAndWorkbenchCopilot(page: Page): Promise<void> {
  // 1. Cmd+K -> search 'coder' -> click agent entry -> lands on /studio Agents tab with coder selected
  await page.keyboard.press('Meta+k');
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await expect(palette).toBeVisible();
  await palette.getByPlaceholder(/Jump to Sessions/).fill('coder');

  const coderAgentItem = palette
    .locator('.fc-palette__item')
    .filter({ has: page.locator('.fc-palette__kind', { hasText: /^agent$/ }) })
    .filter({ hasText: 'coder@1' })
    .first();
  await expect(coderAgentItem).toBeVisible();
  await coderAgentItem.click();
  await expect(palette).toHaveCount(0);

  await expect(page).toHaveURL(/\/studio/);
  await expect(page.getByRole('tab', { name: 'Agents' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByLabel('Agent Name')).toHaveValue('coder');

  // 2. Assistant & Terminal -> select Workbench Copilot ('copilot') -> verify composer enabled -> close
  await page.getByRole('button', { name: /Assistant & Terminal/ }).click();
  const assistant = page.getByLabel('Assistant and terminal');
  await expect(assistant).toBeVisible();
  await expect(assistant).toContainText('I can help with runs, failing steps, and loop drafts');
  const composer = assistant.getByLabel('Message assistant');
  await expect(composer).toBeEnabled();
  await assistant.getByRole('button', { name: 'Close assistant' }).click();
  await expect(assistant).toHaveCount(0);
}

async function exerciseLiveObserverTraceFleetPulseHistoryCyclesAndReplay(
  page: Page,
  ledger: HarnessE2eCleanupLedger,
): Promise<void> {
  // Switch back to All Projects on /sessions so total historical runs (175+) and cross-run pin comparison appear
  await waitForCalmStudioLoaded(page, '/sessions');

  // 1. FleetPulseBar renders 7-day operational metrics
  const pulseBar = page.getByLabel('Fleet operational pulse');
  await expect(pulseBar).toBeVisible();
  await expect(pulseBar).toContainText('Fleet Pulse');
  await expect(pulseBar).toContainText('7d Success Rate (↑):');

  // 2. SessionHistoryControls displays total historical runs (> 50) and executes server-side search
  const historyBar = page.getByLabel('Historical run browser');
  await expect(historyBar).toBeVisible();
  await expect
    .poll(async () => {
      const text = (await historyBar.textContent()) ?? '';
      const match = /Showing\s+\d+\s+of\s+(\d+)\s+historical runs/.exec(text);
      return match ? Number(match[1]) : 0;
    })
    .toBeGreaterThan(50);

  // 3. Submit live health watcher run without restarting factory-worker and wait for Completed + Langfuse trace_id
  const uniqueTask = `Wave 3 live Langfuse observer trace check ${Date.now()}`;
  const submitRes = await page.request.post('/api/runs', {
    data: {
      project: TEMP_PROJECT_NAME,
      task: uniqueTask,
      repo: 'observer/none',
      loop: STARTER_LOOPS.watchHealth,
      params: { prod_health_url: 'http://orchestrator:8080/health' },
    },
  });
  expect(submitRes.status()).toBe(202);
  const { run_id: runId } = (await submitRes.json()) as { run_id: string };
  expect(runId).toBeTruthy();

  let finalStatus = 'Queued';
  for (let attempt = 0; attempt < 30; attempt += 1) {
    await page.waitForTimeout(750);
    const runRes = await page.request.get(`/api/runs/${runId}`);
    if (runRes.ok()) {
      const body = (await runRes.json()) as { status: string };
      finalStatus = body.status;
      if (finalStatus === 'Completed' || finalStatus === 'Failed' || finalStatus === 'Cancelled') {
        break;
      }
    }
  }
  expect(finalStatus).toBe('Completed');

  // Execute a server-side historical search query (GET /api/runs?...) to surface our completed run
  const searchInput = historyBar.getByLabel('Search historical runs');
  await searchInput.fill('Wave 3 live Langfuse observer trace check');
  const queryWait = page.waitForResponse(
    (res) =>
      res.url().includes('/api/runs?') &&
      res.url().includes('search=') &&
      res.request().method() === 'GET',
  );
  await historyBar.getByRole('button', { name: 'Search History' }).click();
  expect((await queryWait).ok()).toBeTruthy();

  // Clear search back to full page so comparable pins from other runs are in state.runs, and open run drawer via URL/row
  await searchInput.fill('');
  const resetWait = page.waitForResponse(
    (res) => res.url().includes('/api/runs') && res.request().method() === 'GET',
  );
  await historyBar.getByRole('button', { name: 'Search History' }).click();
  expect((await resetWait).ok()).toBeTruthy();

  const targetRow = page.locator('.session-row', { hasText: uniqueTask }).first();
  await expect(targetRow).toBeVisible();
  await targetRow.click();

  // 4. Assert SessionDetailDrawer: Execution Steps + duration, Cycles #1, Pinned Closure + Compare Pin diff, Open Trace link
  const drawer = page.getByLabel('Session detail');
  await expect(drawer).toBeVisible();
  await expect(drawer.getByText('Execution Steps')).toBeVisible();
  await expect(drawer.locator('.step-timeline')).toContainText(STARTER_ACTIONS.checkHealthUrl);
  await expect(drawer.locator('.step-timeline')).toContainText(/\d+(\.\d+)?(ms|s)/);

  const traceLink = drawer.getByRole('link', { name: /Open Trace/ }).first();
  await expect(traceLink).toBeVisible();
  const traceHref = await traceLink.getAttribute('href');
  expect(traceHref).toMatch(/^http:\/\/localhost:3002\/trace\/.+/);

  await expect(drawer.getByText(/Execution Cycles \(1\)/)).toBeVisible();
  await expect(drawer.getByText('Cycle #1')).toBeVisible();

  const pinView = drawer.getByLabel('Pin closure');
  await expect(pinView).toBeVisible();
  await expect(pinView).toContainText(STARTER_LOOPS.watchHealth);

  const compareSelect = drawer.getByLabel('Compare Pin Against Run');
  await expect(compareSelect).toBeVisible();
  const comparePinVal = await compareSelect.locator('option').nth(1).getAttribute('value');
  expect(comparePinVal).toBeTruthy();
  await compareSelect.selectOption(comparePinVal!);
  const pinDiff = drawer.getByLabel('Pin diff summary');
  await expect(pinDiff).toBeVisible();
  await expect(pinDiff).toContainText('Hash changed:');

  // 5. Click Replay with Tweaks… -> verify GoalSubmitModal pre-filled -> close with Escape
  await drawer.getByRole('button', { name: 'Replay with Tweaks…' }).click();
  const replayModal = page.getByRole('dialog', { name: 'Submit run' });
  await expect(replayModal).toBeVisible();
  await expect(replayModal.getByLabel('Repository')).toHaveValue('observer/none');
  await expect(replayModal.getByLabel('Loop (exact name@version)')).toHaveValue(STARTER_LOOPS.watchHealth);
  await expect(replayModal.getByLabel('Goal / Task Description')).toHaveValue(uniqueTask);

  await page.keyboard.press('Escape');
  await expect(replayModal).toHaveCount(0);
}

async function fetchJsonSnapshot<T>(path: string): Promise<T | null> {
  const res = await fetch(`${E2E_BASE_URL}${path}`).catch(() => null);
  if (!res || !res.ok) return null;
  return (await res.json()) as T;
}

async function safeHttpDelete(path: string): Promise<void> {
  await fetch(`${E2E_BASE_URL}${path}`, { method: 'DELETE' }).catch(() => undefined);
}

async function cleanupHarnessArtifacts(ledger: HarnessE2eCleanupLedger): Promise<void> {
  await cleanupAgentsMdPrsAndBranches(ledger.openedAgentsMdPrs).catch((err) => {
    console.warn('AGENTS.md GitHub cleanup warning:', err);
  });

  for (const trigId of ledger.tempTriggerIds) {
    await safeHttpDelete(`/api/triggers/${encodeURIComponent(trigId)}`);
  }
  for (const memId of ledger.tempMemoryIds) {
    await safeHttpDelete(`/context-api/memories/${encodeURIComponent(memId)}`);
  }
  for (const skill of ledger.tempSkillNames) {
    await safeHttpDelete(`/context-api/api/skills/${encodeURIComponent(skill)}`);
  }

  if (ledger.tempProjectId) {
    await safeHttpDelete(`/api/projects/${ledger.tempProjectId}`);
  }
  await deleteProjectsByName(ledger.tempProjectName);

  if (ledger.coderDefinitionSnapshot) {
    await fetch(`${E2E_BASE_URL}/context-api/agent-definitions`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(ledger.coderDefinitionSnapshot),
    }).catch(() => undefined);
  }

  if (ledger.initialPlatform) {
    await fetch(`${E2E_BASE_URL}/api/settings/platform`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(ledger.initialPlatform),
    }).catch(() => undefined);
  }

  if (ledger.initialObservability) {
    const cleanObs: ObservabilitySnapshot = {
      ...ledger.initialObservability,
      langfuse_enabled: ledger.langfuseVerifiedHealthy
        ? true
        : ledger.initialObservability.langfuse_enabled,
    };
    await fetch(`${E2E_BASE_URL}/context-api/api/platform-settings/observability`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(cleanObs),
    }).catch(() => undefined);
  }
}

async function deleteProjectsByName(name: string): Promise<void> {
  const res = await fetch(`${E2E_BASE_URL}/api/projects`).catch(() => null);
  if (!res || !res.ok) return;
  const projects = (await res.json()) as Array<{ id: string; name: string }>;
  for (const proj of projects.filter((p) => p.name === name)) {
    await safeHttpDelete(`/api/projects/${proj.id}`);
  }
}

async function cleanupAgentsMdPrsAndBranches(prs: AgentsMdPrRecord[]): Promise<void> {
  const gone = await fetch(`${E2E_BASE_URL}/api/github/registry-token`, { method: 'POST' }); // the control plane mints no GitHub tokens; cleanup uses the operator's own
  if (gone.status !== 404) throw new Error(`registry-token must be 404, got ${gone.status}`);
  const token = process.env.E2E_GITHUB_TOKEN;
  if (!token) return;

  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
    'Content-Type': 'application/json',
  };

  const prNumbers = new Set(prs.map((p) => p.prNumber).filter((n): n is number => n !== null));
  const branchesToDelete = new Set<string>();

  const pullsRes = await fetch(
    `https://api.github.com/repos/${TARGET_REPO}/pulls?state=open&per_page=50`,
    { headers },
  );
  if (pullsRes.ok) {
    const openPulls = (await pullsRes.json()) as Array<{
      number: number;
      head?: { ref?: string };
    }>;
    for (const pr of openPulls) {
      const headRef = pr.head?.ref ?? '';
      if (prNumbers.has(pr.number) || headRef.startsWith('agents-md/')) {
        await fetch(`https://api.github.com/repos/${TARGET_REPO}/pulls/${pr.number}`, {
          method: 'PATCH',
          headers,
          body: JSON.stringify({ state: 'closed' }),
        });
        if (headRef.startsWith('agents-md/')) branchesToDelete.add(headRef);
      }
    }
  }

  const refsRes = await fetch(
    `https://api.github.com/repos/${TARGET_REPO}/git/matching-refs/heads/agents-md/`,
    { headers },
  );
  if (refsRes.ok) {
    const refs = (await refsRes.json()) as Array<{ ref?: string }>;
    for (const item of refs) {
      const shortRef = (item.ref ?? '').replace(/^refs\/heads\//, '');
      if (shortRef.startsWith('agents-md/')) branchesToDelete.add(shortRef);
    }
  }

  for (const branch of branchesToDelete) {
    await fetch(`https://api.github.com/repos/${TARGET_REPO}/git/refs/heads/${branch}`, {
      method: 'DELETE',
      headers,
    });
  }
}
