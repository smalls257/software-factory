#!/usr/bin/env node
// Repeatable 2x Retina Playwright screenshot capture for the Software Factory user guide.
// Principle: Buffer/Shield. The capture runs against the live app and real data, so it is
// READ-ONLY by construction: a network guard aborts every mutating request instead of
// trusting each scene to behave. Blocked requests are listed at the end (Sensor).
import fs from 'node:fs/promises';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { aliasOperatorAccountInScreenshots } from './_user_guide_demo_alias.mjs';
import { captureOpsScenes } from './_user_guide_ops_scenes.mjs';
import { captureCoreScenes } from './_user_guide_scenes.mjs';
import { captureStudioScenes } from './_user_guide_studio_scenes.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(REPO_ROOT, 'docs', 'user-guide', 'screenshots');
const BASE_URL = 'http://localhost:3000';
const VIEWPORT = { width: 1440, height: 920 };
const { chromium, expect } = createRequire(path.join(REPO_ROOT, 'frontend', 'package.json'))('@playwright/test');

// The live-updates channel negotiates with POST; it reads, never writes.
const isReadOnlyRequest = (req) => ['GET', 'HEAD', 'OPTIONS'].includes(req.method()) || req.url().includes('/hubs/');

async function installReadOnlyGuard(context, blocked) {
  await context.route('**/*', (route) => {
    const req = route.request();
    if (isReadOnlyRequest(req)) return route.continue();
    blocked.push(`${req.method()} ${req.url()}`);
    return route.abort('blockedbyclient');
  });
}

async function openRoute(page, route) {
  await page.goto(`${BASE_URL}${route}`, { waitUntil: 'domcontentloaded' });
  await page.getByRole('navigation', { name: 'Workspace sections' }).waitFor({ state: 'visible', timeout: 20_000 });
  await page.waitForTimeout(2500);
}

function makeSnap(page, manifest) {
  return async (meta, opts = {}) => {
    if (opts.height) await page.setViewportSize({ width: VIEWPORT.width, height: opts.height });
    await page.evaluate(() => document.querySelectorAll('.fc-toast').forEach((el) => el.remove()));
    await page.waitForTimeout(350);
    const outPath = path.join(OUT_DIR, meta.file);
    await page.screenshot({ path: outPath });
    if (opts.height) await page.setViewportSize(VIEWPORT);
    const stat = await fs.stat(outPath);
    if (stat.size <= 20_000) throw new Error(`Screenshot ${meta.file} too small (${stat.size} bytes)`);
    manifest.push({ filename: meta.file, title: meta.title, caption: meta.caption, url: page.url(), workspace: meta.workspace, bytes: stat.size });
    console.log(`Captured ${meta.file} (${Math.round(stat.size / 1024)} KB)`);
  };
}

async function main() {
  await fs.mkdir(OUT_DIR, { recursive: true });
  const manifest = [];
  const blocked = [];
  const executablePath = process.env.PLAYWRIGHT_CHROMIUM_PATH;
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  const context = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: 2 });
  await installReadOnlyGuard(context, blocked);
  await aliasOperatorAccountInScreenshots(context);
  const page = await context.newPage();
  const ctx = { page, expect, snap: makeSnap(page, manifest), open: (route) => openRoute(page, route), baseUrl: BASE_URL };
  try {
    await captureCoreScenes(ctx);
    await captureStudioScenes(ctx);
    await captureOpsScenes(ctx);
    const meta = { generatedAt: new Date().toISOString(), viewport: { ...VIEWPORT, deviceScaleFactor: 2 }, screenshots: manifest };
    await fs.writeFile(path.join(OUT_DIR, 'manifest.json'), `${JSON.stringify(meta, null, 2)}\n`);
  } finally {
    if (blocked.length) console.warn(`Read-only guard blocked ${blocked.length} mutating request(s):\n${blocked.join('\n')}`);
    await browser.close();
  }
}

main().catch((err) => { console.error('Screenshot capture failed:', err); process.exitCode = 1; });
