import { expect, test, type Page } from '@playwright/test';
import { attachSensorTraps, waitForCalmStudioLoaded } from './helpers';
import { E2E_BASE_URL } from './stackIdentity';

interface LocalRuntimeSnapshot {
  bridgeReachable: boolean;
  cliInstalled: boolean;
  version: string | null;
  bridgeUrl: string;
  useLocalCliForChat: boolean;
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

interface ProviderRecord {
  id: string;
  display_name: string;
  env_vars?: Record<string, string>;
  available_models: Array<{ id: string; context_window?: number | null }>;
}

interface LocalCliCleanupLedger {
  initialLocalRuntime: LocalRuntimeSnapshot | null;
  initialPlatform: PlatformSettingsSnapshot | null;
  initialObservability: ObservabilitySnapshot | null;
  langfuseVerifiedHealthy: boolean;
  ephemeralProjectId: string | null;
}

const EXPECTED_CLI_VERSION = '2.1.346';
const LIVE_CHAT_VERIFICATION_TOKEN = 'LOCAL_HOST_CLI_VERIFIED';

test.describe('Calm Studio Live Local Host CLI Bridge, Ambient SSO & Toggleable Langfuse E2E', () => {
  test('verifies Local Host CLI bridge, Ambient SSO auth, Codespaces config persistence ($0), Langfuse OFF->ON toggle, live CLI Copilot chat + WebSocket PTY, and Studio Agents dynamic SSO model binding', async ({
    page,
  }) => {
    test.setTimeout(150_000);
    const traps = attachSensorTraps(page);
    const ledger: LocalCliCleanupLedger = {
      initialLocalRuntime: await fetchJson<LocalRuntimeSnapshot>('/api/settings/local-runtime'),
      initialPlatform: await fetchJson<PlatformSettingsSnapshot>('/api/settings/platform'),
      initialObservability: await fetchJson<ObservabilitySnapshot>(
        '/context-api/api/platform-settings/observability',
      ),
      langfuseVerifiedHealthy: false,
      ephemeralProjectId: null,
    };

    try {
      const ambientProvider = await resolveAmbientSsoProvider();
      await verifySettingsLocalBridgeSsoCodespacesAndLangfuse(page, ambientProvider, ledger);
      await verifyLiveStudioChatAndWebSocketPtyViaLocalHostCli(page, ledger);
      await verifyStudioAgentsDynamicAmbientSsoModels(page, ambientProvider);
    } finally {
      await restoreCleanRuntimeState(ledger);
    }

    traps.assertClean([
      /502 GET .*\/deployments/,
      /50[023] GET .*\/jira-issues/,
    ]);
  });
});

async function resolveAmbientSsoProvider(): Promise<ProviderRecord> {
  const providers = (await fetchJson<ProviderRecord[]>('/context-api/providers')) ?? [];
  const ambient = providers.find((p) => p.env_vars?.FACTORY_AUTH_MODE === 'ambient_sso');
  expect(ambient, 'Expected an ambient_sso provider registered in /context-api/providers').toBeTruthy();
  expect(ambient!.available_models.length).toBeGreaterThan(0);
  return ambient!;
}

async function verifySettingsLocalBridgeSsoCodespacesAndLangfuse(
  page: Page,
  ambientProvider: ProviderRecord,
  ledger: LocalCliCleanupLedger,
): Promise<void> {
  await waitForCalmStudioLoaded(page, '/settings');

  // 1. Local Host CLI card shows Connected and version (2.1.346)
  const localCard = page.locator('.calm-card', {
    has: page.getByRole('heading', { name: 'Local Host CLI & Codespace SSO Bridge' }),
  });
  await expect(localCard).toBeVisible();
  const statusPill = localCard.locator('.pill--ok');
  await expect(statusPill).toContainText('Connected');
  await expect(statusPill).toContainText(EXPECTED_CLI_VERSION);

  // 2. Ambient SSO (No API Key) badge + Verify Auth -> Auth Verified
  const providersCard = page.locator('.calm-card', {
    has: page.getByRole('heading', { name: 'Model Providers (/context-api/providers)' }),
  });
  const ssoRow = providersCard.locator('.step-row', {
    has: page.locator('.pill.mono', { hasText: ambientProvider.id }),
  });
  await expect(ssoRow).toBeVisible();
  await expect(ssoRow.locator('.pill--ok', { hasText: 'Ambient SSO (No API Key)' })).toBeVisible();

  const authWait = page.waitForResponse(
    (res) =>
      res.url().includes(`/context-api/providers/${encodeURIComponent(ambientProvider.id)}/auth-status`) &&
      res.request().method() === 'GET',
  );
  await ssoRow.getByRole('button', { name: 'Verify Auth' }).click();
  const authRes = await authWait;
  expect(authRes.ok()).toBeTruthy();
  await expect(ssoRow.locator('.pill--ok', { hasText: 'Auth Verified' })).toBeVisible();

  // 3. Toggle Route Studio Chat & Copilot to Local Host CLI ON
  const toggleBtn = page.getByRole('button', { name: 'Toggle local host CLI for Studio chat' });
  await expect(toggleBtn).toBeVisible();
  if ((await toggleBtn.getAttribute('aria-pressed')) === 'true') {
    const offWait = page.waitForResponse(
      (res) => res.url().includes('/api/settings/local-runtime') && res.request().method() === 'PUT',
    );
    await toggleBtn.click();
    expect((await offWait).ok()).toBeTruthy();
    await expect(toggleBtn).toHaveAttribute('aria-pressed', 'false');
  }

  const onWait = page.waitForResponse(
    (res) => res.url().includes('/api/settings/local-runtime') && res.request().method() === 'PUT',
  );
  await toggleBtn.click();
  expect((await onWait).ok()).toBeTruthy();
  await expect(toggleBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(toggleBtn).toContainText('Enabled — Local Host CLI (Enterprise SSO)');

  const localRtRes = await page.request.get('/api/settings/local-runtime');
  expect(localRtRes.ok()).toBeTruthy();
  const localRtBody = (await localRtRes.json()) as LocalRuntimeSnapshot;
  expect(localRtBody.useLocalCliForChat).toBe(true);

  // 4. Swappable GitHub Credential Mode (Auto / PAT / GitHub App) + Zero Vault cards
  await expect(page.getByText('Vault Secrets (/api/secrets)')).toHaveCount(0);
  const ghModeSelect = page.getByLabel('GitHub credential mode');
  await expect(ghModeSelect).toBeVisible();
  await ghModeSelect.selectOption('pat');
  const ghPutPat = page.waitForResponse(
    (res) => res.url().includes('/api/settings/github-auth') && res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Apply GitHub Auth' }).click();
  expect((await ghPutPat).ok()).toBeTruthy();
  const afterPat = await page.request.get('/api/settings/github-auth');
  expect(((await afterPat.json()) as { configuredMode: string }).configuredMode).toBe('pat');

  await ghModeSelect.selectOption('auto');
  const ghPutAuto = page.waitForResponse(
    (res) => res.url().includes('/api/settings/github-auth') && res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Apply GitHub Auth' }).click();
  expect((await ghPutAuto).ok()).toBeTruthy();

  // 5. Default Sandbox Mode: Codespaces persistence ($0.00 — zero runs submitted!) -> restore Docker
  await verifyCodespacesSandboxPersistenceAndRestoreDocker(page);

  // 6. Langfuse Toggleable OFF -> ON + Test Langfuse -> Connected
  await verifyLangfuseToggleOffAndOn(page, ledger);
}

async function verifyCodespacesSandboxPersistenceAndRestoreDocker(page: Page): Promise<void> {
  const sandboxSelect = page.getByLabel('Default Sandbox Mode');
  await expect(sandboxSelect).toBeVisible();
  await sandboxSelect.selectOption('Codespaces');

  const saveCodespacesWait = page.waitForResponse(
    (res) => res.url().includes('/api/settings/platform') && res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Save Runtime Defaults' }).click();
  expect((await saveCodespacesWait).ok()).toBeTruthy();
  await expect(page.locator('.fc-toast', { hasText: 'Platform settings saved' }).last()).toBeVisible();

  await waitForCalmStudioLoaded(page, '/settings');
  await expect(page.getByLabel('Default Sandbox Mode')).toHaveValue('Codespaces');

  const persistedCodespacesRes = await page.request.get('/api/settings/platform');
  expect(persistedCodespacesRes.ok()).toBeTruthy();
  const persistedCodespaces = (await persistedCodespacesRes.json()) as PlatformSettingsSnapshot;
  expect(persistedCodespaces.defaultSandboxMode).toBe('Codespaces');

  // Restore back to Docker immediately — zero runs submitted while Codespaces was persisted ($0.00 spend)
  await page.getByLabel('Default Sandbox Mode').selectOption('Docker');
  const restoreDockerWait = page.waitForResponse(
    (res) => res.url().includes('/api/settings/platform') && res.request().method() === 'PUT',
  );
  await page.getByRole('button', { name: 'Save Runtime Defaults' }).click();
  expect((await restoreDockerWait).ok()).toBeTruthy();

  const restoredDockerRes = await page.request.get('/api/settings/platform');
  expect(restoredDockerRes.ok()).toBeTruthy();
  const restoredDocker = (await restoredDockerRes.json()) as PlatformSettingsSnapshot;
  expect(restoredDocker.defaultSandboxMode).toBe('Docker');
}

async function verifyLangfuseToggleOffAndOn(
  page: Page,
  ledger: LocalCliCleanupLedger,
): Promise<void> {
  const obsCard = page.locator('form.calm-card', {
    has: page.getByRole('heading', { name: 'Observability & Langfuse Tracing' }),
  });
  await expect(obsCard).toBeVisible();

  const currentObsRes = await page.request.get('/context-api/api/platform-settings/observability');
  expect(currentObsRes.ok()).toBeTruthy();
  const currentObs = (await currentObsRes.json()) as ObservabilitySnapshot;

  const otelCheckbox = obsCard.getByRole('checkbox', { name: 'Enable Langfuse OTel spans' });
  if (currentObs.langfuse_enabled) {
    await expect(otelCheckbox).toBeChecked();
  } else {
    await otelCheckbox.check();
    const primeWait = page.waitForResponse(
      (res) =>
        res.url().includes('/context-api/api/platform-settings/observability') &&
        res.request().method() === 'PUT',
    );
    await obsCard.getByRole('button', { name: 'Save Settings' }).click();
    expect((await primeWait).ok()).toBeTruthy();
    await expect(otelCheckbox).toBeChecked();
  }

  // Toggle OFF -> Save Settings -> verify langfuse_enabled: false
  await otelCheckbox.uncheck();
  const saveOffWait = page.waitForResponse(
    (res) =>
      res.url().includes('/context-api/api/platform-settings/observability') &&
      res.request().method() === 'PUT',
  );
  await obsCard.getByRole('button', { name: 'Save Settings' }).click();
  expect((await saveOffWait).ok()).toBeTruthy();

  const offObsRes = await page.request.get('/context-api/api/platform-settings/observability');
  expect(offObsRes.ok()).toBeTruthy();
  expect(((await offObsRes.json()) as ObservabilitySnapshot).langfuse_enabled).toBe(false);

  // Toggle ON -> Save Settings -> Test Langfuse -> Connected
  await otelCheckbox.check();
  const saveOnWait = page.waitForResponse(
    (res) =>
      res.url().includes('/context-api/api/platform-settings/observability') &&
      res.request().method() === 'PUT',
  );
  await obsCard.getByRole('button', { name: 'Save Settings' }).click();
  expect((await saveOnWait).ok()).toBeTruthy();

  const onObsRes = await page.request.get('/context-api/api/platform-settings/observability');
  expect(onObsRes.ok()).toBeTruthy();
  expect(((await onObsRes.json()) as ObservabilitySnapshot).langfuse_enabled).toBe(true);

  const testLfWait = page.waitForResponse(
    (res) =>
      res.url().includes('/context-api/api/platform-settings/observability/test-langfuse') &&
      res.request().method() === 'POST',
  );
  await obsCard.getByRole('button', { name: 'Test Langfuse' }).click();
  expect((await testLfWait).ok()).toBeTruthy();
  await expect(obsCard.locator('.pill--ok', { hasText: 'Connected' })).toBeVisible();
  ledger.langfuseVerifiedHealthy = true;
}

async function ensureProjectSelectedForTerminal(
  page: Page,
  ledger: LocalCliCleanupLedger,
): Promise<string> {
  const projectSelect = page.getByLabel('Project filter');
  const optionCount = await projectSelect.locator('option').count();
  if (optionCount > 1) {
    const firstProjectId = await projectSelect.locator('option').nth(1).getAttribute('value');
    expect(firstProjectId).toBeTruthy();
    await projectSelect.selectOption(firstProjectId!);
    return firstProjectId!;
  }

  const createRes = await page.request.post('/api/projects', {
    data: {
      name: 'pw-local-cli-pty-project',
      description: 'Ephemeral project for Local Host CLI WebSocket PTY verification',
      repos: ['example-org/health-api'],
    },
  });
  expect(createRes.ok()).toBeTruthy();
  const created = (await createRes.json()) as { id: string };
  ledger.ephemeralProjectId = created.id;
  await waitForCalmStudioLoaded(page, `/settings?project=${created.id}`);
  return created.id;
}

async function verifyLiveStudioChatAndWebSocketPtyViaLocalHostCli(
  page: Page,
  ledger: LocalCliCleanupLedger,
): Promise<void> {
  await ensureProjectSelectedForTerminal(page, ledger);

  // Open Assistant & Terminal via Cmd+J
  await page.keyboard.press('Meta+j');
  const assistant = page.getByLabel('Assistant and terminal');
  await expect(assistant).toBeVisible();
  await expect(assistant.getByLabel('Chat runtime')).toHaveText('Local Host CLI');

  // The assistant is the Workbench Copilot; execute live round-trip through Local Host CLI ($0 API key cost)
  await expect(assistant).toContainText('I can help with runs, failing steps, and loop drafts');

  const prompt = `Reply with the exact token ${LIVE_CHAT_VERIFICATION_TOKEN} and nothing else.`;
  await assistant.getByLabel('Message assistant').fill(prompt);

  const chatWait = page.waitForResponse(
    (res) => res.url().includes('/api/helper/chat') && res.request().method() === 'POST',
    { timeout: 60_000 },
  );
  await assistant.getByRole('button', { name: 'Send' }).click();
  const chatRes = await chatWait;
  expect(chatRes.ok(), `Expected 200 from /api/helper/chat, got ${chatRes.status()}`).toBeTruthy();
  const chatBody = (await chatRes.json()) as {
    assistantMessage?: { content?: string | null } | null;
    reply?: string;
    response?: string;
    message?: string;
  };
  const replyText =
    chatBody.assistantMessage?.content ??
    chatBody.reply ??
    chatBody.response ??
    chatBody.message ??
    '';
  expect(replyText).toContain(LIVE_CHAT_VERIFICATION_TOKEN);

  // Assert the assistant's reply (excluding the user prompt bubble) renders inside .chat-bubble
  const assistantReplyBubble = assistant.locator('.chat-bubble:not(.user)', {
    hasText: LIVE_CHAT_VERIFICATION_TOKEN,
  });
  await expect(assistantReplyBubble).toBeVisible({ timeout: 15_000 });

  // Switch to Terminal tab -> ensure Local Host CLI runtime mode -> assert WebSocket PTY connected
  await assistant.getByRole('tab', { name: 'Terminal' }).click();
  const terminal = assistant.locator('.fc-terminal');
  await expect(terminal).toBeVisible();

  const localCliModeBtn = terminal
    .getByRole('group', { name: 'Terminal runtime' })
    .getByRole('button', { name: 'Local Host CLI' });
  if ((await localCliModeBtn.getAttribute('aria-pressed')) !== 'true') {
    await localCliModeBtn.click();
  }
  await expect(localCliModeBtn).toHaveAttribute('aria-pressed', 'true');
  await expect(terminal.locator('[data-status="connected"]')).toBeVisible({ timeout: 15_000 });
  await expect(terminal.locator('.fc-terminal__error')).toHaveCount(0);

  await assistant.getByRole('button', { name: 'Close assistant' }).click();
  await expect(assistant).toHaveCount(0);
}

async function verifyStudioAgentsDynamicAmbientSsoModels(
  page: Page,
  ambientProvider: ProviderRecord,
): Promise<void> {
  await page.locator('.nav-rail').getByRole('button', { name: /^Studio/ }).click();
  await expect(page).toHaveURL(/\/studio/);

  await page.getByRole('tab', { name: 'Agents' }).click();
  await expect(page.getByLabel('Org agents list')).toBeVisible();

  await page.getByRole('button', { name: '+ New Agent' }).click();
  const providerSelect = page.getByLabel('Provider');
  await expect(providerSelect).toBeVisible();
  await expect(
    providerSelect.locator(`option[value="${ambientProvider.id}"]`),
  ).toBeAttached();

  await providerSelect.selectOption(ambientProvider.id);
  await expect(providerSelect).toHaveValue(ambientProvider.id);

  const modelSelect = page.getByLabel('Model Binding');
  await expect(modelSelect).toBeVisible();
  for (const model of ambientProvider.available_models) {
    await expect(modelSelect.locator(`option[value="${model.id}"]`)).toBeAttached();
  }
  await expect(modelSelect).toHaveValue(ambientProvider.available_models[0].id);

  if (ambientProvider.available_models.length > 1) {
    const secondModelId = ambientProvider.available_models[1].id;
    await modelSelect.selectOption(secondModelId);
    await expect(modelSelect).toHaveValue(secondModelId);
  }
}

async function fetchJson<T>(path: string): Promise<T | null> {
  const res = await fetch(`${E2E_BASE_URL}${path}`).catch(() => null);
  if (!res || !res.ok) return null;
  return (await res.json()) as T;
}

async function restoreCleanRuntimeState(ledger: LocalCliCleanupLedger): Promise<void> {
  if (ledger.ephemeralProjectId) {
    await fetch(`${E2E_BASE_URL}/api/projects/${ledger.ephemeralProjectId}`, {
      method: 'DELETE',
    }).catch(() => undefined);
  }

  await fetch(`${E2E_BASE_URL}/api/settings/local-runtime`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      useLocalCliForChat: ledger.initialLocalRuntime?.useLocalCliForChat ?? false,
    }),
  }).catch(() => undefined);

  if (ledger.initialPlatform) {
    await fetch(`${E2E_BASE_URL}/api/settings/platform`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...ledger.initialPlatform,
        defaultSandboxMode: 'Docker',
      }),
    }).catch(() => undefined);
  }

  if (ledger.initialObservability) {
    await fetch(`${E2E_BASE_URL}/context-api/api/platform-settings/observability`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...ledger.initialObservability,
        langfuse_enabled: ledger.langfuseVerifiedHealthy
          ? true
          : ledger.initialObservability.langfuse_enabled,
      }),
    }).catch(() => undefined);
  }
}
