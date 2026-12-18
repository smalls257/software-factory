import { expect, type Page, type Response } from '@playwright/test';
import { E2E_BASE_URL } from './stackIdentity';

export interface SensorTraps {
  pageErrors: string[];
  consoleErrors: string[];
  httpErrors: string[];
  assertClean(allowHttpPatterns?: RegExp[]): void;
}

export function attachSensorTraps(page: Page): SensorTraps {
  const pageErrors: string[] = [];
  const consoleErrors: string[] = [];
  const httpErrors: string[] = [];

  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });
  page.on('response', (res: Response) => {
    const status = res.status();
    if (status >= 400) {
      httpErrors.push(`${status} ${res.request().method()} ${res.url()}`);
    }
  });

  return {
    pageErrors,
    consoleErrors,
    httpErrors,
    assertClean(allowHttpPatterns: RegExp[] = []) {
      expect(pageErrors, `Uncaught pageerror: ${pageErrors.join(' | ')}`).toEqual([]);
      const allowedStatuses = new Set(
        httpErrors
          .filter((entry) => allowHttpPatterns.some((re) => re.test(entry)))
          .map((entry) => entry.split(' ')[0]),
      );
      const unexpectedConsole = consoleErrors.filter((msg) => {
        const m = msg.match(/^Failed to load resource: the server responded with a status of (\d+)/);
        return !(m && allowedStatuses.has(m[1]));
      });
      expect(unexpectedConsole, `console.error emitted: ${unexpectedConsole.join(' | ')}`).toEqual([]);
      const unexpectedHttp = httpErrors.filter(
        (entry) => !allowHttpPatterns.some((re) => re.test(entry)),
      );
      expect(unexpectedHttp, `Unexpected HTTP >=400: ${unexpectedHttp.join(' | ')}`).toEqual([]);
    },
  };
}

export async function waitForCalmStudioLoaded(page: Page, path = '/sessions'): Promise<void> {
  await page.goto(path, { waitUntil: 'domcontentloaded' });
  await expect(page.locator('.calm-app-shell')).toBeVisible();
  await expect(page.locator('.nav-rail .nav-item.active')).toBeVisible();
}

export async function safeApiDelete(page: Page, path: string): Promise<void> {
  await page.request.delete(`${E2E_BASE_URL}${path}`).catch(() => undefined);
}
