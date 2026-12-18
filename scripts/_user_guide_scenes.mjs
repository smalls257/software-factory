// Scenes 01-06: Sessions, run drawer, Submit Run modal, command palette, assistant (read-only).
export async function captureCoreScenes(ctx) {
  await captureSessionsOverview(ctx);
  await captureRunDrawer(ctx);
  await captureSubmitRunModal(ctx);
  await capturePaletteAndAssistant(ctx);
}

async function captureSessionsOverview({ page, expect, snap, open }) {
  await open('/sessions');
  const decisions = page.locator('section.session-group', { hasText: 'Needs Your Decision' });
  await expect(decisions).toBeVisible();
  await page.getByRole('button', { name: 'About Needs Your Decision' }).hover();
  await snap({
    file: '01-sessions-needs-your-decision.png',
    title: 'Sessions: Needs Your Decision, Fleet Pulse and Run History',
    caption: 'Each Needs Your Decision row shows a short title, the linked repository issue, its age, how long it ran and a short run id. The small i beside the group heading explains what lands here.',
    workspace: 'sessions',
  });

  const pulse = page.getByLabel('Fleet operational pulse');
  await pulse.getByRole('button', { name: 'Details' }).click();
  await expect(pulse.getByRole('columnheader', { name: /Steps Completed/ })).toBeVisible();
  await snap({
    file: '01b-fleet-pulse-details.png',
    title: 'Fleet Pulse Details: One Row per Loop Agent',
    caption: 'The Details table lists each loop agent with its Invocations, how many were Autonomous, Manual or Unknown, and its Steps Completed and Steps Failed.',
    workspace: 'sessions',
  }, { height: 1500 });
  await pulse.getByRole('button', { name: 'Hide Details' }).click();
}

async function openCompletedRun({ page, expect }, titleFragment) {
  await page.getByRole('button', { name: 'Completed', exact: true }).first().click();
  await page.locator('.session-row', { hasText: titleFragment }).first().click();
  const drawer = page.getByLabel('Session detail');
  await expect(drawer.getByText(/^Execution Steps/).first()).toBeVisible();
  return drawer;
}

const scrollDrawerTo = (locator) => locator.evaluate((el) => el.scrollIntoView({ block: 'start' }));

async function captureRunDrawer(ctx) {
  const { page, expect, snap } = ctx;
  const drawer = await openCompletedRun(ctx, 'CONTRIBUTING.md');
  await snap({
    file: '02-run-drawer-steps.png',
    title: 'Run Drawer: Header, Recovery Actions and Execution Steps',
    caption: 'Opening a run shows its status, repository and loop, the recovery buttons, and Execution Steps with per-step duration, outcome and an Open Trace link.',
    workspace: 'sessions',
  }, { height: 1100 });

  // ChoiceSelect, not a native <select>: open the list, then pick the first other run.
  await drawer.getByRole('button', { name: 'Compare Recipe With Another Run' }).click();
  await page.getByRole('listbox', { name: 'Compare Recipe With Another Run' })
    .getByRole('option').filter({ hasNotText: /no comparison/i }).first().click();
  await scrollDrawerTo(drawer.getByText(/^Loop Recipe/).first());
  await snap({
    file: '02b-run-drawer-loop-recipe.png',
    title: 'Run Drawer: Loop Recipe, Recipe Comparison and Execution Cycles',
    caption: 'The Loop Recipe card names the loop, its version and node count, and opens it in Studio. Compare Recipe With Another Run shows what differs between two runs; Execution Cycles lists each cycle with its State JSON.',
    workspace: 'sessions',
  }, { height: 1100 });

  await scrollDrawerTo(drawer.getByText(/Run Log History/));
  await drawer.getByLabel('Search worker logs').fill('commit');
  await snap({
    file: '02c-run-log-history.png',
    title: 'Run Log History with Cycle, Step and Stream Filters',
    caption: 'A finished run shows Run Log History (a running one shows Live Run Logs). Filter by Cycle, Step or Stream, search to highlight matches, and read agent, tool and system lines in different colors.',
    workspace: 'sessions',
  }, { height: 1100 });

  await drawer.getByRole('button', { name: /Pop out/ }).first().click();
  await page.getByPlaceholder('Search (Enter = next)…').fill('commit');
  await snap({
    file: '02d-run-log-popout.png',
    title: 'Pop Out: Run Logs at Full Size',
    caption: 'Pop out opens the logs in a large window with search, previous and next match, and Copy. JSON panes elsewhere in the app have the same Pop out button.',
    workspace: 'sessions',
  });
  await page.keyboard.press('Escape');
  await drawer.getByRole('button', { name: 'Close detail' }).click();
}

async function captureSubmitRunModal({ page, expect, snap }) {
  await page.getByRole('button', { name: '+ New Session' }).click();
  const modal = page.getByRole('dialog', { name: /Submit run/i });
  await expect(modal).toBeVisible();
  await modal.getByPlaceholder('Search open issues by number or title').click();
  await modal.getByRole('option').first().click();
  await expect(modal.getByLabel(/Goal/)).not.toHaveValue('');
  await snap({
    file: '03-submit-run-modal.png',
    title: 'Submit Run: Issue Picker Fills the Title and Description',
    caption: 'The wide Submit Run window lets you pick an open issue to prefill the title and description, shows links to the GitHub or Jira issue, and lists each loop at its newest published version. It is closed without submitting.',
    workspace: 'sessions',
  }, { height: 1250 });
  await modal.getByRole('button', { name: 'Cancel' }).click();
  await expect(modal).toHaveCount(0);
}

async function capturePaletteAndAssistant({ page, expect, snap }) {
  await page.getByRole('button', { name: 'Open command palette' }).click();
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await expect(palette).toBeVisible();
  await palette.getByRole('textbox').fill('todo');
  await expect(palette.locator('.fc-palette__item').first()).toBeVisible();
  await snap({
    file: '04-command-palette.png',
    title: 'Command Palette (⌘K) Instant Jump',
    caption: 'The palette searches projects, agents, loops and attention items from anywhere in the app.',
    workspace: 'sessions',
  });
  await page.keyboard.press('Escape');

  await page.getByRole('button', { name: /Assistant & Terminal/ }).click();
  await expect(page.getByLabel('Assistant and terminal')).toBeVisible();
  await snap({
    file: '05-assistant-chat.png',
    title: 'Assistant Drawer Scoped to the Active Project',
    caption: 'The Assistant & Terminal drawer opens beside any screen. Choose whether chat runs in the container or on your workstation (Local Host CLI). No message is sent in this capture.',
    workspace: 'sessions',
  });
  await page.getByRole('button', { name: 'Close assistant' }).click();
}
