// The guide is captured from a live stack whose repositories belong to the operator running the
// capture. Rewriting what the page shows (not the stack) keeps the capture read-only while
// stopping the operator's account name from being published in every shipped screenshot.
// The names to rewrite are the operator's own, so they are read from a file outside the repo
// (one regex per line; see docs/sharing.md) and never spelled or encoded here.
import { existsSync, readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';

const IDENTIFIERS_FILE = process.env.FACTORY_PERSONAL_IDENTIFIERS_FILE
  || join(homedir(), '.config/software-factory/personal-identifiers.txt');
const ALIASES = existsSync(IDENTIFIERS_FILE)
  ? readFileSync(IDENTIFIERS_FILE, 'utf8').split('\n').map((line) => line.trim()).filter(Boolean)
    .map((source) => [new RegExp(source, 'gi'), 'example-org'])
  : [];

function rewriteInPage(aliases) {
  const swap = (text) => aliases.reduce((acc, [pattern, demo]) => acc.replace(new RegExp(pattern[0], 'gi'), demo), text);
  const rewriteNode = (node) => {
    // Writing an unchanged value still queues a mutation, which would re-trigger this observer forever.
    if (node.nodeType === Node.TEXT_NODE && swap(node.nodeValue) !== node.nodeValue) node.nodeValue = swap(node.nodeValue);
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    for (const attr of ['placeholder', 'title', 'aria-label', 'value']) {
      const current = node.getAttribute(attr);
      if (current !== null && swap(current) !== current) node.setAttribute(attr, swap(current));
    }
    // A field's typed or bound text is a DOM property, not the `value` attribute, and changing it fires no mutation.
    if (['INPUT', 'TEXTAREA'].includes(node.tagName) && swap(node.value) !== node.value) node.value = swap(node.value);
    node.childNodes.forEach(rewriteNode);
  };
  new MutationObserver(() => rewriteNode(document.documentElement)).observe(document, {
    subtree: true, childList: true, characterData: true, attributes: true,
  });
  setInterval(() => rewriteNode(document.documentElement), 200);
}

export async function aliasOperatorAccountInScreenshots(context) {
  const serializable = ALIASES.map(([pattern, demo]) => [[pattern.source], demo]);
  await context.addInitScript(rewriteInPage, serializable);
}
