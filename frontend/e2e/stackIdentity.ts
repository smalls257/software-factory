// Browser tests write real rows. Binding to the stack's reported identity (not
// its port) means an overridden URL cannot point them at live data. There is
// deliberately no override switch.
export const E2E_BASE_URL = process.env.PLAYWRIGHT_BASE_URL ?? 'http://localhost:3100';

export function assertE2eStack(health: unknown): void {
  const role = readStackRole(health);
  if (role === 'e2e') return;
  throw new Error(
    `Refusing to run browser tests: this stack reports stack_role="${role}". ` +
      'Start the test stack with ./scripts/e2e-stack.sh up.',
  );
}

export async function fetchStackHealth(baseURL: string): Promise<unknown> {
  const response = await fetch(`${baseURL}/context-api/health`);
  if (!response.ok) {
    throw new Error(`Cannot identify the stack at ${baseURL}: /context-api/health returned ${response.status}.`);
  }
  return response.json();
}

function readStackRole(health: unknown): unknown {
  if (typeof health !== 'object' || health === null) return undefined;
  return (health as { stack_role?: unknown }).stack_role;
}
