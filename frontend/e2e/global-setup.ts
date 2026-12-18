import type { FullConfig } from '@playwright/test';
import { assertE2eStack, fetchStackHealth } from './stackIdentity';

// Goes through the frontend's /context-api proxy so it identifies the exact
// stack the browser will talk to.
export default async function globalSetup(config: FullConfig): Promise<void> {
  const baseURL = config.projects[0].use.baseURL as string;
  assertE2eStack(await fetchStackHealth(baseURL));
}
