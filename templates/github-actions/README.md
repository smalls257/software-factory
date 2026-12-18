# AWS OIDC Gated CI/CD Template

This directory contains a turnkey GitHub Actions workflow (`aws-cicd-gated.yml`) for building, testing, and deploying services to AWS using **OpenID Connect (OIDC)** federation with **no long-lived AWS IAM access keys**, paired with environment protection gates and Software Factory's `run_github_deploy` observer Loop.

## 1. Configure AWS IAM OIDC Identity Provider

If your AWS account does not already trust GitHub Actions OIDC tokens, create the identity provider in IAM:

- **Provider URL:** `https://token.actions.githubusercontent.com`
- **Audience:** `sts.amazonaws.com`

Attach a trust policy to your deployment IAM role (`AWS_OIDC_ROLE_ARN`, and optionally `AWS_PROD_OIDC_ROLE_ARN`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::<ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com"
        },
        "StringLike": {
          "token.actions.githubusercontent.com:sub": "repo:<OWNER>/<REPO>:*"
        }
      }
    }
  ]
}
```

Scope `token.actions.githubusercontent.com:sub` to `repo:<OWNER>/<REPO>:environment:production` for production roles.

## 2. Configure GitHub Repository Secrets, Variables, and Environments

1. Copy `aws-cicd-gated.yml` to `.github/workflows/aws-cicd-gated.yml` in your repository.
2. Add **Repository Secrets**:
   - `AWS_OIDC_ROLE_ARN` — IAM role ARN for staging (and default) deployments.
   - `AWS_PROD_OIDC_ROLE_ARN` — optional separate IAM role ARN for production.
3. Add **Repository Variables**:
   - `AWS_REGION` — AWS region (defaults to `us-east-1`).
   - `ECR_REPOSITORY` — Amazon ECR repository name (defaults to repository name).
   - `STAGING_HEALTH_URL` — optional HTTPS health URL probed after staging deploy.
   - `PROD_HEALTH_URL` — optional HTTPS health URL probed after production deploy.
4. In GitHub **Settings -> Environments**, create `staging` and `production`, and enable **Required reviewers** on `production`.

## 3. Pair with Software Factory (`run_github_deploy`)

The `run_github_deploy` Loop is part of the starter library, so a plain clone already has it. See
[docs/starter-library.md](../../docs/starter-library.md).

The `run_github_deploy` Loop runs in `execution_mode="observer"` (no sandbox container needed):

1. `wait_for_approval@1` pauses for operator approval before anything starts.
2. `start_github_workflow@1` dispatches `aws-cicd-gated.yml`.
3. `wait_for_github_workflow@1` waits for the GitHub Actions run to finish.
4. `check_health_url@1` checks the deployed health endpoint.
5. `ask_for_help@1` creates an attention item in the orchestrator if any stage fails.
