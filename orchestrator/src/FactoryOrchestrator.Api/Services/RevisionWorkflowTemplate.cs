namespace FactoryOrchestrator.Api.Services;

/// <summary>The workflow committed into attached repos so reviewer feedback reaches the Factory.</summary>
internal static class RevisionWorkflowTemplate
{
    public const string Path = ".github/workflows/factory-revision.yml";

    public const string Yaml = """
        name: "Factory \u2014 Address Review Feedback"

        # Triggered automatically when a reviewer requests changes on an agent PR,
        # or manually from the Actions tab to kick off a revision for any agent branch.
        on:
          pull_request_review:
            types: [submitted]
          workflow_dispatch:
            inputs:
              pr_number:
                description: "PR number to address"
                required: true
                type: number
              branch:
                description: "PR branch name (must start with agent/)"
                required: true
                type: string
              feedback:
                description: "Feedback for the agent to address"
                required: false
                default: "Please address the review feedback on this PR."

        # The job only forwards a signed webhook; it never needs to read or write the repo.
        permissions: {}

        jobs:
          request-revision:
            # Automatic: only changes_requested on agent/ branches of this repo. A fork PR
            # must never reach the self-hosted runner, which holds the webhook secret.
            # Manual: only agent/ branches (validation on the input)
            if: |
              (github.event_name == 'workflow_dispatch' &&
               startsWith(inputs.branch, 'agent/')) ||
              (github.event_name == 'pull_request_review' &&
               github.event.review.state == 'changes_requested' &&
               startsWith(github.event.pull_request.head.ref, 'agent/') &&
               github.event.pull_request.head.repo.full_name == github.repository)
            runs-on: [self-hosted]
            steps:
              - name: Forward to Factory orchestrator
                # Every expression goes through env: so dispatch inputs are data to the shell,
                # never script text. jq builds the JSON so quotes in feedback cannot break out.
                env:
                  ORCHESTRATOR_URL: ${{ secrets.FACTORY_ORCHESTRATOR_URL }}
                  WEBHOOK_SECRET: ${{ secrets.FACTORY_WEBHOOK_SECRET }}
                  EVENT_NAME: ${{ github.event_name }}
                  REPOSITORY: ${{ github.repository }}
                  ACTOR: ${{ github.actor }}
                  PR_NUMBER: ${{ inputs.pr_number }}
                  BRANCH: ${{ inputs.branch }}
                  FEEDBACK: ${{ inputs.feedback }}
                run: |
                  if [[ "$EVENT_NAME" == "workflow_dispatch" ]]; then
                    # Build a synthetic pull_request_review payload for the manual trigger
                    PAYLOAD=$(jq -n \
                      --arg feedback "$FEEDBACK" --arg actor "$ACTOR" \
                      --arg branch "$BRANCH" --arg repo "$REPOSITORY" \
                      --argjson number "$PR_NUMBER" \
                      '{action: "submitted",
                        review: {state: "changes_requested", body: $feedback, user: {login: $actor}},
                        pull_request: {number: $number,
                                       html_url: "https://github.com/\($repo)/pull/\($number)",
                                       head: {ref: $branch}},
                        repository: {full_name: $repo}}')
                  else
                    PAYLOAD=$(cat "$GITHUB_EVENT_PATH")
                  fi

                  SIG="sha256=$(printf '%s' "$PAYLOAD" | \
                    openssl dgst -sha256 -hmac "$WEBHOOK_SECRET" | awk '{print $2}')"

                  curl -sf --max-time 10 \
                    -X POST "$ORCHESTRATOR_URL/webhooks/github" \
                    -H "Content-Type: application/json" \
                    -H "X-GitHub-Event: pull_request_review" \
                    -H "X-Hub-Signature-256: $SIG" \
                    -d "$PAYLOAD"
                  echo "Revision request sent to Factory"
        """;
}
