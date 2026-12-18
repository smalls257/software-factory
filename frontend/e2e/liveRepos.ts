// Live-GitHub specs act on real repositories that belong to whoever runs them, so the owner is
// operator input. Naming one in the repo would also ship that account's identity to every clone.
export const E2E_GITHUB_OWNER = process.env.E2E_GITHUB_OWNER ?? '';

export const LIVE_REPOS_SKIP_REASON =
  'Set E2E_GITHUB_OWNER to a GitHub user or org that owns the repos these specs use ' +
  '(uat-golden-api, health-api, health-check-service, t6); skipping the live-GitHub spec.';
