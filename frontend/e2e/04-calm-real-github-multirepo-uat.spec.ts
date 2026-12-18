import { expect, test, type Page } from '@playwright/test';
import { attachSensorTraps, waitForCalmStudioLoaded } from './helpers';
import { E2E_BASE_URL } from './stackIdentity';
import { E2E_GITHUB_OWNER, LIVE_REPOS_SKIP_REASON } from './liveRepos';
import { STARTER_ACTIONS, STARTER_LOOPS, starterLoopName } from '../src/core/starterLibrary';

interface OpenedPrRecord {
  repo: string;
  prUrl: string;
  branch: string;
  path: string;
}

interface SwarmRunTelemetry {
  openedPrs: OpenedPrRecord[];
  tempProjectId: string | null;
  uiBugsObserved: string[];
}

const TARGET_AGENT_REPO = `${E2E_GITHUB_OWNER}/uat-golden-api`;
const TARGET_NODE_REPO = `${E2E_GITHUB_OWNER}/t6`;
const ATTACHED_REPOS = ['health-api', 'health-check-service', 'uat-golden-api'].map((repo) => `${E2E_GITHUB_OWNER}/${repo}`);

test.describe('Calm Studio Real-GitHub Multi-Repo Operator UAT (Persona A)', () => {
  test.skip(!E2E_GITHUB_OWNER, LIVE_REPOS_SKIP_REASON);
  test('syncs real GitHub artifacts, discovers live MCP tools, opens real PRs across 2 repos, manages 3-repo intake/CI/CD/triggers, and cleans up', async ({ page }) => {
    test.setTimeout(180_000);
    const traps = attachSensorTraps(page);
    const telemetry: SwarmRunTelemetry = {
      openedPrs: [],
      tempProjectId: null,
      uiBugsObserved: [],
    };

    try {
      await exerciseOrgRegistryWorkspace(page);
      await exerciseStudioWorkspace(page, telemetry);
      await exerciseMultiRepoIntakeWorkspace(page, telemetry);
      await exerciseSessionsChromeAndSettings(page, telemetry);
      await verifyLiveWorkerObserverRunWithInheritedSlot(page, telemetry);

      expect(telemetry.uiBugsObserved, `UI regressions observed: ${telemetry.uiBugsObserved.join(' | ')}`).toEqual([]);
      console.log('SWARM_PERSONA_A_TELEMETRY:', JSON.stringify(telemetry));
    } finally {
      await cleanupAllArtifacts(telemetry);
    }

    traps.assertClean([
      /502 GET .*\/deployments/,
      /50[023] GET .*\/jira-issues/,
      /50[23] POST .*\/context-api\/providers\/.+\/models\/refresh/,
    ]);
  });
});

async function exerciseOrgRegistryWorkspace(page: Page): Promise<void> {
  await safeHttpDelete('/context-api/api/sources/pw-swarm-gh-assets');
  await waitForCalmStudioLoaded(page, '/registry');
  await syncExistingHealthApiSource(page);
  await addAndSyncUatAssetsSource(page);
  await verifyAndCrudSkillsTab(page);
  await verifyAndCrudPromptsTab(page);
  await verifyAndTogglePluginsTab(page);
  await verifyAndDiscoverMcpToolsTab(page);
  await verifyAndUpdateContainersTab(page);
}

async function syncExistingHealthApiSource(page: Page): Promise<void> {
  const card = page.locator('.fc-drawer-card', { hasText: 'health-api-skills' });
  await expect(card).toBeVisible();
  await expect(card).toContainText(`https://github.com/${E2E_GITHUB_OWNER}/health-api.git`);
  await card.getByRole('button', { name: 'Sync' }).click();
  await expect(page.locator('.fc-toast', { hasText: 'Synced "health-api-skills"' }).last()).toBeVisible({ timeout: 25_000 });
  await expect(card.locator('.fc-badge--ok')).toContainText('ok');
  await expect(card.locator('.fc-provenance-chip', { hasText: /^sha:[0-9a-f]{7}$/ })).toBeVisible();
}

async function addAndSyncUatAssetsSource(page: Page): Promise<void> {
  await page.getByLabel('Name', { exact: true }).fill('pw-swarm-gh-assets');
  await page.getByLabel('Kind').selectOption('git_repo');
  await page.getByLabel('Repository / Manifest URL').fill(`https://github.com/${E2E_GITHUB_OWNER}/uat-golden-api.git`);
  await page.getByLabel('Branch').fill('calm-uat-assets');
  await page.getByLabel('Auth Mode').selectOption('github_token');
  await page.getByRole('button', { name: 'Add Source' }).click();

  const card = page.locator('.fc-drawer-card', { hasText: 'pw-swarm-gh-assets' });
  await expect(card).toBeVisible();
  await card.getByRole('button', { name: 'Sync' }).click();
  await expect(page.locator('.fc-toast', { hasText: 'Synced "pw-swarm-gh-assets"' }).last()).toBeVisible({ timeout: 25_000 });
  await expect(card.locator('.fc-badge--ok')).toContainText('ok');
  await expect(card).toContainText('sha:69ec96c');
}

async function verifyAndCrudSkillsTab(page: Page): Promise<void> {
  await page.getByRole('tab', { name: /^Skills \(/ }).click();
  const triage = page.locator('.fc-drawer-card', { hasText: 'uat-multi-repo-triage' });
  await expect(triage).toBeVisible();
  await expect(triage).toContainText('sha:69ec96c');
  const addEp = page.locator('.fc-drawer-card', { hasText: 'add-endpoint' });
  await expect(addEp).toBeVisible();
  await expect(addEp.locator('.fc-provenance-chip', { hasText: /^sha:[0-9a-f]{7}$/ })).toBeVisible();

  await page.getByLabel('Name', { exact: true }).fill('pw-swarm-manual-skill');
  await page.getByLabel('Description', { exact: true }).fill('Temporary swarm skill');
  await page.getByLabel('Instructions', { exact: true }).fill('Keep repository boundaries isolated.');
  await page.getByRole('button', { name: 'Save Skill' }).click();
  const manual = page.locator('.fc-drawer-card', { hasText: 'pw-swarm-manual-skill' });
  await expect(manual).toBeVisible();
  await page.getByRole('button', { name: 'Delete skill pw-swarm-manual-skill' }).click();
  await expect(manual).toHaveCount(0);
}

async function verifyAndCrudPromptsTab(page: Page): Promise<void> {
  await page.getByRole('tab', { name: /^Prompts \(/ }).click();
  const synced = page.locator('.fc-drawer-card', { hasText: 'uat-cross-repo-review' });
  await expect(synced).toBeVisible();
  await expect(synced).toContainText('sha:69ec96c');

  await page.getByLabel('Name', { exact: true }).fill('pw-swarm-manual-prompt');
  await page.getByLabel('Description', { exact: true }).fill('Temporary swarm prompt');
  await page.getByLabel('Template', { exact: true }).fill('Inspect cross-repo contract for {{ repo }}.');
  await page.getByRole('button', { name: 'Save Prompt' }).click();
  const manual = page.locator('.fc-drawer-card', { hasText: 'pw-swarm-manual-prompt' });
  await expect(manual).toBeVisible();
  await page.getByRole('button', { name: 'Delete prompt pw-swarm-manual-prompt' }).click();
  await expect(manual).toHaveCount(0);
}

async function verifyAndTogglePluginsTab(page: Page): Promise<void> {
  await page.getByRole('tab', { name: /^Plugins \(/ }).click();
  const bundle = page.locator('.fc-drawer-card', { hasText: 'uat-ops-bundle' });
  await expect(bundle).toBeVisible();
  await expect(bundle).toContainText('sha:69ec96c');
  await expect(bundle.locator('.fc-badge--ok')).toContainText('enabled');

  await bundle.getByRole('button', { name: 'Disable' }).click();
  await expect(bundle.locator('.fc-badge')).toContainText('disabled');
  await bundle.getByRole('button', { name: 'Enable' }).click();
  await expect(bundle.locator('.fc-badge--ok')).toContainText('enabled');
}

async function verifyAndDiscoverMcpToolsTab(page: Page): Promise<void> {
  await page.getByRole('tab', { name: /^MCP Tools \(/ }).click();
  const mcpCard = page.locator('.fc-drawer__list .fc-drawer-card', { hasText: 'uat_repo_mcp' });
  await expect(mcpCard).toBeVisible();
  await mcpCard.getByRole('button', { name: 'Discover Tools' }).click();

  const discovery = page.getByLabel('MCP discovery result');
  await expect(discovery).toBeVisible({ timeout: 20_000 });
  await expect(discovery).toContainText('uat_check_endpoint');
  await expect(discovery).toContainText('uat_list_services');
  await expect(mcpCard).toContainText('2 tool(s)');
}

async function verifyAndUpdateContainersTab(page: Page): Promise<void> {
  await page.getByRole('tab', { name: /^Containers \(/ }).click();
  await expect(page.getByText(/Declared Agent Images/)).toBeVisible();
  await expect(page.locator('td', { hasText: 'software-factory-sandbox-<stack>:latest' })).toBeVisible();

  const capInput = page.getByLabel('Max Concurrent');
  const currentCap = await capInput.inputValue();
  const putWait = page.waitForResponse(
    (res) => res.url().includes('/api/agent-containers/settings') && res.request().method() === 'PUT',
  );
  await capInput.fill(currentCap || '4');
  await page.getByRole('button', { name: 'Update Cap' }).click();
  expect((await putWait).ok()).toBeTruthy();
}

async function exerciseStudioWorkspace(page: Page, telemetry: SwarmRunTelemetry): Promise<void> {
  // Navigate via left rail first to detect whether syncSource updated agentDefinitions in SPA store.
  await page.locator('.nav-rail').getByRole('button', { name: /^Studio/ }).click();
  await expect(page).toHaveURL(/\/studio/);

  await exerciseMacroAndChildLoopAuthoring(page);
  await exerciseAgentAuthoringAndRealGitPr(page, telemetry);
  await exerciseCatalogNodeScaffoldAndRealGitPr(page, telemetry);
}

async function exerciseMacroAndChildLoopAuthoring(page: Page): Promise<void> {
  const loopSelect = page.getByLabel('Select loop');
  await expect(loopSelect.locator('option[value="uat_github_probe"]')).toBeAttached();
  await loopSelect.selectOption(starterLoopName(STARTER_LOOPS.deliverFeature));

  for (const stageTitle of ['1. Discovery', '2. Build', '3. Review', '4. Deploy', '5. Observe']) {
    await expect(page.locator('.macro-stage-title', { hasText: stageTitle })).toBeVisible();
  }

  await page.getByRole('button', { name: '+ Add Stage' }).click();
  const stageInspector = page.getByLabel('Lifecycle stage inspector');
  await stageInspector.getByLabel('Stage Name').fill('6. Swarm Canary');
  await stageInspector.getByLabel('Exit Gate').selectOption('no_critical_issues');
  await stageInspector.getByLabel('On Failure Route').selectOption({ index: 1 });
  await expect(page.locator('.macro-stage-title', { hasText: '6. Swarm Canary' })).toBeVisible();
  await stageInspector.getByRole('button', { name: 'Remove Stage' }).click();
  await expect(page.locator('.macro-stage-title', { hasText: '6. Swarm Canary' })).toHaveCount(0);

  await page.getByRole('tab', { name: 'Python SDK' }).click();
  await expect(page.locator('.code-pre')).toContainText('return loop.phases(');
  await page.getByRole('tab', { name: 'JSON' }).click();
  await expect(page.locator('.code-pre')).toContainText('"phases"');
  await page.getByRole('tab', { name: 'Visual' }).click();

  await drillIntoObserveChildLoopAndBindParams(page);
}

async function drillIntoObserveChildLoopAndBindParams(page: Page): Promise<void> {
  await page.locator('.macro-stage-card', { hasText: '5. Observe' }).getByRole('button', { name: 'Open Child Loop →' }).click();
  const flowHost = page.getByTestId('dag-flow-canvas');
  await expect(flowHost).toBeVisible();
  const box = await flowHost.boundingBox();
  expect(box).not.toBeNull();
  expect(box!.width).toBeGreaterThan(300);
  expect(box!.height).toBeGreaterThanOrEqual(500);

  await page.getByLabel('Node palette').getByRole('button', { name: new RegExp(`\\+ ${STARTER_ACTIONS.checkHealthUrl}@`) }).first().click();
  const inspector = page.getByLabel('Typed node parameter inspector');
  await expect(inspector).toBeVisible();
  await inspector.getByRole('button', { name: /Use Project \$\{slot\}/ }).first().click();

  await inspector.getByPlaceholder('Add parameter key…').fill('swarm_timeout_ms');
  await inspector.getByRole('button', { name: '+ Bind' }).click();
  await expect(inspector.locator('label', { hasText: 'swarm_timeout_ms' })).toBeVisible();

  await page.getByLabel('Loop zoom breadcrumbs').locator('.crumb-link').first().click();
  await expect(page.locator('.macro-stage-title', { hasText: '1. Discovery' })).toBeVisible();
}

async function exerciseAgentAuthoringAndRealGitPr(page: Page, telemetry: SwarmRunTelemetry): Promise<void> {
  await page.getByRole('tab', { name: 'Agents' }).click();
  await expect(page.getByLabel('Org agents list').getByRole('button', { name: /uat-repo-scout@/ })).toBeVisible();

  await page.getByRole('button', { name: '+ New Agent' }).click();
  await page.getByLabel('Agent Name').fill('pw-swarm-agent');
  await page.getByRole('button', { name: 'Read / Write Sandbox' }).click();
  await expect(page.getByRole('button', { name: 'Read-Only Observer' })).toBeVisible();

  const skillsGroup = page.locator('.field-group', { hasText: 'Attached Skills (from Git)' });
  await expect(skillsGroup.locator('.chip-toggle', { hasText: 'uat-cross-repo-review' })).toHaveCount(0);

  const chipBindings: ReadonlyArray<{ rowLabel: string; chipName: string }> = [
    { rowLabel: 'Attached Skills (from Git)', chipName: 'uat-multi-repo-triage' },
    { rowLabel: 'Attached Prompts (from Git)', chipName: 'uat-cross-repo-review' },
    { rowLabel: 'Attached MCP Tool Servers', chipName: 'uat_repo_mcp' },
    { rowLabel: 'Attached Plugins', chipName: 'uat-ops-bundle' },
  ];
  for (const { rowLabel, chipName } of chipBindings) {
    const row = page.locator('.field-group', { hasText: rowLabel });
    await row.locator('.chip-toggle', { hasText: chipName }).click();
    await expect(row.locator('.chip-toggle.on', { hasText: `✓ ${chipName}` })).toBeVisible();
  }

  await page.getByRole('button', { name: 'Publish to Registry' }).click();
  await expect(page.locator('.fc-toast', { hasText: 'Published agent pw-swarm-agent@1 to Org Registry' }).last()).toBeVisible();
  await expect(page.getByLabel('Agent Name')).toHaveValue('pw-swarm-agent');

  await page.getByRole('button', { name: 'Publish + Open Git PR' }).click();
  const prRecord = await submitArtifactPrModal(
    page,
    telemetry,
    TARGET_AGENT_REPO,
    'agents/pw-swarm-agent.json',
    `Opened PR for agents/pw-swarm-agent.json on ${TARGET_AGENT_REPO}`,
  );
  telemetry.openedPrs.push(prRecord);
}

async function exerciseCatalogNodeScaffoldAndRealGitPr(page: Page, telemetry: SwarmRunTelemetry): Promise<void> {
  await page.getByRole('tab', { name: 'Tools & Action Nodes (Git)' }).click();
  const nodesRail = page.getByLabel('Catalog nodes list');
  await page.getByRole('button', { name: '+ Scaffold New Node' }).click();

  await expect(page.getByLabel('Declared Input / State Reads (comma-separated)')).toHaveValue('');
  await expect(page.getByLabel('Declared Outputs / State Writes')).toHaveValue('error');
  await page.getByLabel('Node Name').fill('pw_swarm_node');
  await expect(page.getByLabel('Git Python Function Ref')).toHaveValue('factory.catalog_nodes.pw_swarm_node.NODE_IMPL.run');

  const saveWait = page.waitForResponse(
    (res) => res.url().includes('/context-api/api/catalog/nodes') && ['POST', 'PUT'].includes(res.request().method()),
  );
  await page.getByRole('button', { name: 'Update Schema in Registry' }).click();
  const saveRes = await saveWait;
  expect(saveRes.ok(), `Expected 2xx saving catalog node, got ${saveRes.status()}`).toBeTruthy();
  await expect(nodesRail.getByRole('button', { name: /^pw_swarm_node@/ })).toBeVisible();

  await page.getByRole('button', { name: 'Scaffold Node PR in Git' }).click();
  const prRecord = await submitArtifactPrModal(
    page,
    telemetry,
    TARGET_NODE_REPO,
    'factory/catalog_nodes/pw_swarm_node.py',
    `Opened PR for factory/catalog_nodes/pw_swarm_node.py on ${TARGET_NODE_REPO}`,
  );
  telemetry.openedPrs.push(prRecord);
}

async function submitArtifactPrModal(
  page: Page,
  _telemetry: SwarmRunTelemetry,
  targetRepo: string,
  expectedPath: string,
  expectedToast: string,
): Promise<OpenedPrRecord> {
  const modal = page.getByRole('dialog', { name: 'Publish and Open Git PR' });
  await expect(modal).toBeVisible();
  await expect(modal.getByLabel('Allowlisted Repository Path')).toHaveValue(expectedPath);
  await modal.getByLabel('Target GitHub Repository (owner/repo)').fill(targetRepo);

  const prResponsePromise = page.waitForResponse(
    (res) => res.url().includes(`/api/github/${targetRepo}/artifact-pr`) && res.request().method() === 'POST',
    { timeout: 30_000 },
  );
  await modal.getByRole('button', { name: 'Commit & Open PR' }).click();
  const prResponse = await prResponsePromise;
  expect(prResponse.ok(), `Expected 200 opening PR on ${targetRepo}`).toBeTruthy();
  const body = (await prResponse.json()) as { prUrl: string; branch: string; path: string };

  await expect(page.locator('.fc-toast', { hasText: expectedToast }).last()).toBeVisible({ timeout: 15_000 });
  await expect(modal).toHaveCount(0);
  expect(body.prUrl).toContain(`https://github.com/${targetRepo}/pull/`);
  expect(body.branch.startsWith('studio/')).toBeTruthy();
  return { repo: targetRepo, prUrl: body.prUrl, branch: body.branch, path: body.path };
}

async function exerciseMultiRepoIntakeWorkspace(page: Page, telemetry: SwarmRunTelemetry): Promise<void> {
  await page.locator('.nav-rail').getByRole('button', { name: /^Project & Intake/ }).click();
  await expect(page).toHaveURL(/\/intake/);

  telemetry.tempProjectId = await createMultiRepoProject(page);
  await attachDetachAndReattachRepos(page, telemetry);
  await configureProjectSlotsAndJiraJql(page);
  await verifyAllIssuesAcrossRepos(page);
  await verifyRealCicdRunsAndJobSteps(page);
  await verifyMultiRepoTriggersLifecycle(page);
}

async function createMultiRepoProject(page: Page): Promise<string> {
  await page.getByRole('button', { name: '+ New Project (Inherit Org Defaults)' }).click();
  const modal = page.getByRole('dialog', { name: 'Create project inheriting org defaults' });
  await expect(modal).toBeVisible();
  await modal.getByLabel('Project Name').fill('pw-swarm-multirepo');
  await modal.getByLabel('GitHub Repository').fill(ATTACHED_REPOS[0]);
  await modal.getByLabel('Jira Project Key').fill('SWARM');
  await modal.getByLabel('${stack} Override').fill('python');
  await modal.getByRole('button', { name: 'Create & Inherit Org Defaults' }).click();
  await expect(modal).toHaveCount(0);

  await expect(page).toHaveURL(/project=([0-9a-f-]+)/);
  const projectId = /project=([0-9a-f-]+)/.exec(page.url())?.[1] ?? '';
  expect(projectId).toBeTruthy();
  return projectId;
}

async function attachDetachAndReattachRepos(page: Page, telemetry: SwarmRunTelemetry): Promise<void> {
  const panel = page.getByLabel('Attached project repositories');
  const repoInput = panel.getByLabel('Attach repository (owner/repo)');

  await repoInput.fill(ATTACHED_REPOS[1]);
  await panel.getByRole('button', { name: '+ Attach Repo' }).click();
  await expect(panel).toContainText('Attached GitHub Repositories (2)');

  await repoInput.fill(ATTACHED_REPOS[2]);
  await panel.getByRole('button', { name: '+ Attach Repo' }).click();
  await expect(panel).toContainText('Attached GitHub Repositories (3)');

  const detachWait = page.waitForResponse(
    (res) => res.url().includes('/repos/') && res.request().method() === 'DELETE',
  );
  await panel.getByRole('button', { name: `Detach repo ${ATTACHED_REPOS[1]}` }).click();
  const detachRes = await detachWait;
  if (detachRes.status() === 404) {
    telemetry.uiBugsObserved.push(
      'ProjectsController.cs:122 [HttpDelete("{id:guid}/repos/{repo}")] 404s on URL-encoded owner/repo slugs (%2F decoded by Kestrel into 2 segments; needs {*repo} catch-all)',
    );
    await expect(page.locator('.fc-error-banner')).toContainText('404');
    const dismissBtn = page.getByRole('button', { name: 'Dismiss projects error' });
    if ((await dismissBtn.count()) > 0) await dismissBtn.click();
    await expect(panel).toContainText('Attached GitHub Repositories (3)');
  } else {
    expect(detachRes.ok()).toBeTruthy();
    await expect(panel).toContainText('Attached GitHub Repositories (2)');
    await repoInput.fill(ATTACHED_REPOS[1]);
    await panel.getByRole('button', { name: '+ Attach Repo' }).click();
    await expect(panel).toContainText('Attached GitHub Repositories (3)');
  }
}

async function configureProjectSlotsAndJiraJql(page: Page): Promise<void> {
  await page.getByLabel('Default Delivery Loop').selectOption(STARTER_LOOPS.deliverFeature);
  await page.getByLabel('${deploy_workflow}').fill('ci.yml');
  await page.getByLabel('${prod_health_url}').fill('https://health-api.internal/healthz');

  await page.getByRole('button', { name: 'Manual Queue (Pick & Run)' }).click();
  await expect(page.getByRole('button', { name: 'Auto-Launch Matching Tickets' })).toBeVisible();
  await page.getByRole('button', { name: 'Auto-Launch Matching Tickets' }).click();
  await expect(page.getByRole('button', { name: 'Manual Queue (Pick & Run)' })).toBeVisible();

  for (const typeName of ['Story', 'Sub-task']) {
    const chip = page.locator('.chip-toggle', { hasText: typeName });
    if (!((await chip.textContent()) ?? '').includes('✓')) await chip.click();
  }
  await page.locator('.chip-toggle', { hasText: 'Ready for Dev' }).click();
  await page.getByLabel('Include Labels').fill('swarm-ready');
  await page.getByLabel('Exclude Labels').fill('do-not-run');
  await page.getByLabel('Parent Epic Key').fill('SWARM-10');

  const jql = page.getByTestId('live-jql-preview');
  await expect(jql).toContainText('project = "SWARM"');
  await expect(jql).toContainText('"Story"');
  await expect(jql).toContainText('"Sub-task"');
  await expect(jql).toContainText('"Ready for Dev"');
  await expect(jql).toContainText('parent = "SWARM-10"');
  await expect(jql).toContainText('labels in ("swarm-ready")');
  await expect(jql).toContainText('labels not in ("do-not-run")');

  await page.getByRole('button', { name: 'Save Project Bindings' }).click();
  await expect(page.locator('.fc-toast', { hasText: 'Saved bindings for pw-swarm-multirepo' }).last()).toBeVisible();
}

async function verifyAllIssuesAcrossRepos(page: Page): Promise<void> {
  await page.getByRole('tab', { name: 'All Issues (GitHub & Jira)' }).click();
  const repoSelect = page.getByLabel('Issues repository');
  await repoSelect.selectOption(`${E2E_GITHUB_OWNER}/health-api`);
  await expect(page.locator('table.table-clean tr', { hasText: '#1' }).first()).toBeVisible({ timeout: 15_000 });

  const uatIssuesWait = page.waitForResponse((res) =>
    res.url().includes(`/api/github/${E2E_GITHUB_OWNER}/uat-golden-api/issues`),
  );
  await repoSelect.selectOption(`${E2E_GITHUB_OWNER}/uat-golden-api`);
  expect((await uatIssuesWait).ok()).toBeTruthy();

  await repoSelect.selectOption(`${E2E_GITHUB_OWNER}/health-api`);
  await expect(page.locator('table.table-clean tr', { hasText: '#1' }).first()).toBeVisible({ timeout: 15_000 });

  await page.getByRole('button', { name: '+ New Issue' }).click();
  await expect(page.getByLabel('Issue Title')).toBeVisible();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByLabel('Issue Title')).toHaveCount(0);
}

async function verifyRealCicdRunsAndJobSteps(page: Page): Promise<void> {
  await page.getByRole('tab', { name: 'CI/CD & Cloud Deploys' }).click();
  const cicdRepoSelect = page.getByLabel('CI/CD repository');
  await cicdRepoSelect.selectOption(`${E2E_GITHUB_OWNER}/health-api`);
  await page.getByRole('button', { name: 'Refresh CI/CD' }).click();

  const runsList = page.getByLabel('GitHub Workflow Runs');
  const firstRunCard = runsList.locator('.fc-drawer-card').first();
  await expect(firstRunCard).toBeVisible({ timeout: 20_000 });

  await firstRunCard.getByRole('button', { name: 'Jobs' }).click();
  const jobsSection = firstRunCard.locator('[aria-label^="Jobs for run "]');
  await expect(jobsSection).toBeVisible({ timeout: 20_000 });
  await expect(jobsSection.locator('.fc-drawer-form').first()).toBeVisible();
  await expect(jobsSection.locator('.fc-provenance-chip').first()).toBeVisible();
}

async function verifyMultiRepoTriggersLifecycle(page: Page): Promise<void> {
  await page.getByRole('tab', { name: 'Automation Triggers' }).click();

  await page.getByLabel('Trigger Name').fill('pw-swarm-pr-trigger');
  await page.getByLabel('Firing Kind').selectOption('pull_request');
  await page.getByLabel('Target Loop (name@version)').fill(STARTER_LOOPS.reviewPullRequest);
  await page.getByLabel('Repository').fill(`${E2E_GITHUB_OWNER}/health-api`);
  await page.getByRole('button', { name: '+ Create Trigger' }).click();

  const prRow = page.locator('tr', { hasText: 'pw-swarm-pr-trigger' });
  await expect(prRow).toBeVisible();
  await expect(prRow).toContainText(`${E2E_GITHUB_OWNER}/health-api`);

  await page.getByLabel('Trigger Name').fill('pw-swarm-merge-trigger');
  await page.getByLabel('Firing Kind').selectOption('branch_merge');
  await page.getByLabel('Target Loop (name@version)').fill(STARTER_LOOPS.deliverFeature);
  await page.getByLabel('Repository').fill(`${E2E_GITHUB_OWNER}/uat-golden-api`);
  await page.getByRole('button', { name: '+ Create Trigger' }).click();

  const mergeRow = page.locator('tr', { hasText: 'pw-swarm-merge-trigger' });
  await expect(mergeRow).toBeVisible();
  await expect(mergeRow).toContainText(`${E2E_GITHUB_OWNER}/uat-golden-api`);

  await prRow.getByRole('button', { name: 'Active' }).click();
  await expect(prRow.getByRole('button', { name: 'Paused' })).toBeVisible();
  await prRow.getByRole('button', { name: 'Paused' }).click();
  await expect(prRow.getByRole('button', { name: 'Active' })).toBeVisible();

  await prRow.getByRole('button', { name: 'Delete' }).click();
  await expect(prRow).toHaveCount(0);
  await mergeRow.getByRole('button', { name: 'Delete' }).click();
  await expect(mergeRow).toHaveCount(0);
}

async function exerciseSessionsChromeAndSettings(page: Page, telemetry: SwarmRunTelemetry): Promise<void> {
  await page.locator('.nav-rail').getByRole('button', { name: /^Sessions/ }).click();
  await expect(page).toHaveURL(/\/sessions/);

  await verifyMultiRepoGoalSubmitModal(page, telemetry, telemetry.tempProjectId!);
  await verifySessionsFiltersSearchGroupsAndDrawer(page);
  await verifyCommandPaletteAssistantAndTheme(page);
  await verifySettingsWorkspace(page, telemetry);
}

async function verifyMultiRepoGoalSubmitModal(
  page: Page,
  _telemetry: SwarmRunTelemetry,
  projectId: string,
): Promise<void> {
  await page.getByRole('button', { name: '+ New Session' }).click();
  const modal = page.getByRole('dialog', { name: 'Submit run' });
  await expect(modal).toBeVisible();

  const projSelect = modal.getByLabel(/Project \(Supplies/);
  if ((await projSelect.count()) > 0) {
    await projSelect.selectOption(projectId);
  }

  for (const repo of ATTACHED_REPOS) {
    await expect(modal.locator(`#goal-submit-repos option[value="${repo}"]`).first()).toBeAttached();
  }
  await expect(modal.getByLabel('Loop Params (JSON)')).toHaveValue(/"stack":\s*"python"/);
  await modal.getByRole('button', { name: 'Cancel' }).click();
  await expect(modal).toHaveCount(0);
}

async function verifySessionsFiltersSearchGroupsAndDrawer(page: Page): Promise<void> {
  await page.getByLabel('Project filter').selectOption('');
  for (const chipLabel of ['Needs Me', 'Active', 'Observers', 'Completed', 'All']) {
    await page.getByLabel('Session priority filter').getByRole('button', { name: chipLabel, exact: true }).click();
  }

  const search = page.getByLabel('Filter sessions');
  await search.fill('health-api');
  await search.fill('');

  const groups = page.locator('.session-group');
  if ((await groups.count()) > 0) {
    const firstGroup = groups.first();
    await firstGroup.getByRole('button', { name: 'Collapse' }).click();
    await expect(firstGroup.getByRole('button', { name: 'Expand' })).toBeVisible();
    await firstGroup.getByRole('button', { name: 'Expand' }).click();
    await expect(firstGroup.getByRole('button', { name: 'Collapse' })).toBeVisible();
  }

  const rows = page.locator('.session-row');
  if ((await rows.count()) > 0) {
    await rows.first().click();
    const drawer = page.getByLabel('Session detail');
    if ((await drawer.count()) > 0) {
      await expect(drawer.getByText('Execution Steps')).toBeVisible();
      await drawer.getByRole('button', { name: 'Close detail' }).click();
      await expect(drawer).toHaveCount(0);
    }
  }
}

async function verifyCommandPaletteAssistantAndTheme(page: Page): Promise<void> {
  await page.keyboard.press('Meta+j');
  const assistant = page.getByLabel('Assistant and terminal');
  await expect(assistant).toBeVisible();
  await assistant.getByRole('tab', { name: 'Terminal' }).click();
  await expect(assistant.locator('.fc-terminal')).toBeVisible();
  await assistant.getByRole('tab', { name: 'Assistant' }).click();
  await assistant.getByRole('button', { name: 'Close assistant' }).click();
  await expect(assistant).toHaveCount(0);

  await page.getByRole('button', { name: 'Dark Mode' }).click();
  await expect(page.locator('.calm-app-shell')).toHaveAttribute('data-theme', 'dark');
  await page.getByRole('button', { name: 'Light Mode' }).click();
  await expect(page.locator('.calm-app-shell')).toHaveAttribute('data-theme', 'light');

  await page.keyboard.press('Meta+k');
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await expect(palette).toBeVisible();
  await palette.getByPlaceholder(/Jump to Sessions/).fill('Settings');
  await palette.locator('.fc-palette__item', { hasText: 'Settings' }).first().click();
  await expect(page).toHaveURL(/\/settings/);
}

async function verifySettingsWorkspace(page: Page, _telemetry: SwarmRunTelemetry): Promise<void> {
  const statusWait = page.waitForResponse((res) => res.url().includes('/api/github/status'));
  await page.getByRole('button', { name: 'Refresh Status' }).click();
  expect((await statusWait).ok()).toBeTruthy();
  await expect(page.getByText(/app · connected/)).toBeVisible();

  const refreshModelsBtn = page.getByRole('button', { name: 'Refresh Models' });
  if ((await refreshModelsBtn.count()) > 0) {
    const modelsWait = page.waitForResponse((res) => res.url().includes('/models/refresh'));
    await refreshModelsBtn.first().click();
    await modelsWait;
  }

  const obsCard = page.locator('form.calm-card', { hasText: 'Observability & Langfuse Tracing' });
  const lfWait = page.waitForResponse((res) => res.url().includes('/test-langfuse'));
  await obsCard.getByRole('button', { name: 'Test Langfuse' }).click();
  expect((await lfWait).ok()).toBeTruthy();
  await expect(obsCard.locator('.pill', { hasText: /Connected|Unreachable/ })).toBeVisible();
  await expect(page.getByText('Cloud OIDC & Sandbox Runtime Defaults')).toBeVisible();
}

async function verifyLiveWorkerObserverRunWithInheritedSlot(
  page: Page,
  telemetry: SwarmRunTelemetry,
): Promise<void> {
  if (!telemetry.tempProjectId) return;
  const cfgRes = await page.request.put(`/api/projects/${telemetry.tempProjectId}/config`, {
    data: {
      defaultLoopRef: STARTER_LOOPS.watchHealth,
      slotOverrides: { stack: 'python', prod_health_url: 'http://orchestrator:8080/health' },
      jiraProjectKey: 'SWARM',
    },
  });
  expect(cfgRes.ok()).toBeTruthy();

  const submitRes = await page.request.post('/api/runs', {
    data: {
      project: 'pw-swarm-multirepo',
      task: 'Live swarm observer health probe inheriting DefaultLoopRef and prod_health_url slot',
      repo: 'observer/none',
      loop: null,
      params: null,
    },
  });
  expect(submitRes.status()).toBe(202);
  const { run_id: runId } = (await submitRes.json()) as { run_id: string };
  expect(runId).toBeTruthy();

  let finalStatus = 'Queued';
  for (let i = 0; i < 20; i += 1) {
    await page.waitForTimeout(750);
    const runRes = await page.request.get(`/api/runs/${runId}`);
    if (runRes.ok()) {
      const runBody = (await runRes.json()) as { status: string };
      finalStatus = runBody.status;
      if (finalStatus === 'Completed' || finalStatus === 'Failed' || finalStatus === 'Cancelled') break;
    }
  }
  expect(finalStatus).toBe('Completed');
}

async function safeHttpDelete(path: string): Promise<void> {
  await fetch(`${E2E_BASE_URL}${path}`, { method: 'DELETE' }).catch(() => undefined);
}

async function cleanupAllArtifacts(telemetry: SwarmRunTelemetry): Promise<void> {
  await cleanupGitHubTestPrsAndBranches(telemetry.openedPrs).catch((err) => {
    console.warn('GitHub cleanup warning:', err);
  });

  if (telemetry.tempProjectId) {
    await safeHttpDelete(`/api/projects/${telemetry.tempProjectId}`);
  }
  await deleteProjectByName('pw-swarm-multirepo');

  const deletePaths = [
    '/context-api/api/sources/pw-swarm-gh-assets',
    '/context-api/api/skills/pw-swarm-manual-skill',
    '/context-api/api/skills/uat-multi-repo-triage',
    '/context-api/api/prompts/pw-swarm-manual-prompt',
    '/context-api/api/prompts/uat-cross-repo-review',
    '/context-api/api/plugins/uat-ops-bundle',
    '/context-api/api/tools/uat_check_endpoint',
    '/context-api/api/tools/uat_list_services',
    '/context-api/api/mcp-servers/uat_repo_mcp',
    '/context-api/api/catalog/nodes/pw_swarm_node',
  ];
  for (const path of deletePaths) {
    await safeHttpDelete(path);
  }
  await deactivateSwarmCatalogNodes();
}

async function deactivateSwarmCatalogNodes(): Promise<void> {
  const res = await fetch(`${E2E_BASE_URL}/context-api/api/catalog/nodes`).catch(() => null);
  if (!res || !res.ok) return;
  const nodes = (await res.json()) as Array<{ name: string }>;
  for (const node of nodes.filter((n) => n.name.startsWith('pw_swarm_node'))) {
    await safeHttpDelete(`/context-api/api/catalog/nodes/${node.name}`);
  }
}

async function deleteProjectByName(name: string): Promise<void> {
  const res = await fetch(`${E2E_BASE_URL}/api/projects`).catch(() => null);
  if (!res || !res.ok) return;
  const projects = (await res.json()) as Array<{ id: string; name: string }>;
  for (const proj of projects.filter((p) => p.name === name)) {
    await safeHttpDelete(`/api/projects/${proj.id}`);
  }
}

async function cleanupGitHubTestPrsAndBranches(openedPrs: OpenedPrRecord[]): Promise<void> {
  const gone = await fetch(`${E2E_BASE_URL}/api/github/registry-token`, { method: 'POST' }); // control plane mints no GitHub tokens now
  if (gone.status !== 404) throw new Error(`registry-token must be 404, got ${gone.status}`);
  const token = process.env.E2E_GITHUB_TOKEN;
  if (!token) return;

  const headers = {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
    'Content-Type': 'application/json',
  };
  const trackedBranches = new Set(openedPrs.map((p) => p.branch));
  const isOurBranch = (ref: string) =>
    ref.startsWith('studio/') &&
    (trackedBranches.has(ref) || ref.includes('pw-swarm') || ref.includes('pw_swarm'));

  for (const repo of [TARGET_AGENT_REPO, TARGET_NODE_REPO]) {
    const pullsRes = await fetch(`https://api.github.com/repos/${repo}/pulls?state=open&per_page=50`, { headers });
    const branchesToDelete = new Set<string>(
      openedPrs.filter((p) => p.repo === repo).map((p) => p.branch),
    );
    if (pullsRes.ok) {
      const pulls = (await pullsRes.json()) as Array<{ number: number; head?: { ref?: string } }>;
      for (const pr of pulls) {
        const headRef = pr.head?.ref ?? '';
        if (isOurBranch(headRef)) {
          await fetch(`https://api.github.com/repos/${repo}/pulls/${pr.number}`, {
            method: 'PATCH',
            headers,
            body: JSON.stringify({ state: 'closed' }),
          });
          branchesToDelete.add(headRef);
        }
      }
    }

    const refsRes = await fetch(`https://api.github.com/repos/${repo}/git/matching-refs/heads/studio/`, { headers });
    if (refsRes.ok) {
      const refs = (await refsRes.json()) as Array<{ ref?: string }>;
      for (const item of refs) {
        const shortRef = (item.ref ?? '').replace(/^refs\/heads\//, '');
        if (isOurBranch(shortRef)) branchesToDelete.add(shortRef);
      }
    }

    for (const branch of branchesToDelete) {
      if (branch === 'calm-uat-assets') continue;
      await fetch(`https://api.github.com/repos/${repo}/git/refs/heads/${branch}`, {
        method: 'DELETE',
        headers,
      });
    }
  }
}
