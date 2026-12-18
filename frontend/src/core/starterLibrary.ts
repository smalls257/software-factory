// The one place the frontend names starter loops and actions. A rename is a
// one-file change here; starterLibraryNames.test.ts fails if a literal
// reappears elsewhere under src/.
export const STARTER_LOOPS = {
  buildFeature: 'build_feature@8',
  reviewPullRequest: 'review_pull_request@6',
  triageTicket: 'triage_ticket@3',
  watchHealth: 'watch_health@1',
  runGithubDeploy: 'run_github_deploy@2',
  deliverFeature: 'deliver_feature@10',
} as const;

export const STARTER_ACTIONS = {
  checkHealthUrl: 'check_health_url',
  waitForApproval: 'wait_for_approval',
  startGithubWorkflow: 'start_github_workflow',
  waitForGithubWorkflow: 'wait_for_github_workflow',
  askForHelp: 'ask_for_help',
  scorePullRequestRisk: 'score_pull_request_risk',
  mergePullRequest: 'merge_pull_request',
} as const;

export type StarterLoopRef = (typeof STARTER_LOOPS)[keyof typeof STARTER_LOOPS];

/** The loop name without its `@version` suffix, for places that key by name. */
export function starterLoopName(ref: StarterLoopRef): string {
  return ref.split('@')[0];
}
