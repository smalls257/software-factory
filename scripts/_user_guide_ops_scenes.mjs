// Scenes 14-19 and 21: Project & Intake, Org Registry, Settings, tracing sign-in (read-only).
export async function captureOpsScenes(ctx) {
  await captureProjectScope(ctx);
  await captureIssuesCicdTriggers(ctx);
  await captureRegistry(ctx);
  await captureSettingsAndTracing(ctx);
}

async function captureProjectScope({ page, expect, snap, open }) {
  await open('/intake');
  await expect(page.getByLabel('Attached project repositories')).toContainText('Attached GitHub Repositories');
  await snap({
    file: '14-intake-project-scope.png',
    title: 'Project Scope and Intake',
    caption: 'A project attaches one or more GitHub repositories, shows a codebase quality snapshot, and sets the default loop and ${slot} values that its runs inherit.',
    workspace: 'intake',
  }, { height: 1100 });

  const editButton = page.getByRole('button', { name: /Edit AGENTS.md guardrails for/ }).first();
  await editButton.click();
  const modal = page.getByRole('dialog', { name: /AGENTS.md Guardrail Studio/ });
  await expect(modal).toBeVisible();
  await expect(modal.getByLabel('Markdown Guardrail Rules')).not.toHaveValue('');
  await snap({
    file: '15-intake-agents-md-guardrail-studio.png',
    title: 'AGENTS.md Guardrail Studio',
    caption: 'The studio loads the repository AGENTS.md so you can read or edit the rules before opening a pull request. It is closed here without opening one.',
    workspace: 'intake',
  });
  await modal.getByRole('button', { name: 'Cancel' }).click();
}

async function captureIssuesCicdTriggers({ page, expect, snap }) {
  await page.getByRole('tab', { name: 'All Issues (GitHub & Jira)' }).click();
  await expect(page.getByText(/All Tracker Issues \(/)).toBeVisible({ timeout: 15_000 });
  await snap({
    file: '16a-intake-work-items.png',
    title: 'All Issues from GitHub and Jira',
    caption: 'Open issues from the attached repositories in one table, each with a New Session button that starts a run for it.',
    workspace: 'intake',
  }, { height: 1000 });

  await page.getByRole('tab', { name: 'CI/CD & Cloud Deploys' }).click();
  await page.waitForTimeout(2500);
  await snap({
    file: '16b-intake-cicd-actions.png',
    title: 'CI/CD and Cloud Deploys',
    caption: 'Pick a repository, workflow file and branch to review or dispatch GitHub Actions workflows.',
    workspace: 'intake',
  }, { height: 1000 });

  await page.getByRole('tab', { name: 'Automation Triggers' }).click();
  await expect(page.getByText('Create Automation Trigger')).toBeVisible();
  await snap({
    file: '17-intake-automation-triggers.png',
    title: 'Automation Triggers',
    caption: 'A trigger starts a session by itself when an event happens. Choose the event, the loop and repository, whether a person must approve each start, and how overlapping events are handled.',
    workspace: 'intake',
  }, { height: 1200 });
}

async function captureRegistry({ page, expect, snap, open }) {
  await open('/registry');
  await page.getByRole('tab', { name: /^MCP Tools \(/ }).click();
  await expect(page.getByText('Needs setup.').first()).toBeVisible();
  await snap({
    file: '18a-registry-mcp-servers.png',
    title: 'Org Registry: MCP Servers Explain Why They Are Not Ready',
    caption: 'A server that cannot run yet says why under Needs setup. Servers you add yourself also get an Edit button; built-in ones are managed by the platform.',
    workspace: 'registry',
  }, { height: 900 });

  await page.getByRole('tab', { name: /^Memories \(/ }).click();
  await expect(page.getByRole('button', { name: 'Show Recent' })).toBeVisible();
  await snap({
    file: '18b-registry-memories.png',
    title: 'Org Registry: Memories',
    caption: 'The Memories tab opens on recent memories. Search by meaning, filter by type, and pin a new memory with a scope and a confidence.',
    workspace: 'registry',
  }, { height: 900 });
}

async function captureSettingsAndTracing({ page, expect, snap, open, baseUrl }) {
  await open('/settings');
  await expect(page.getByText('GitHub & Tracker Writeback')).toBeVisible();
  await snap({
    file: '19-settings.png',
    title: 'Settings: GitHub, Tracing, Host CLI, Providers and Sandbox Defaults',
    caption: 'One page for GitHub credentials, Langfuse tracing, the Local Host CLI bridge, model providers, and default sandbox and cloud settings.',
    workspace: 'settings',
  }, { height: 2600 });

  const tracingUrl = baseUrl.replace(':3000', ':3002');
  await page.goto(tracingUrl, { waitUntil: 'networkidle', timeout: 20_000 });
  await snap({
    file: '21-langfuse-sign-in.png',
    title: 'Tracing UI (Langfuse) Sign-In',
    caption: 'Open Trace links lead to the tracing UI on port 3002. Sign in there to read prompts, tool calls and timings for a step.',
    workspace: 'langfuse',
  });
}
