/**
 * Bounded `bash` tool for the pi engine: registering a tool named "bash" replaces pi's native,
 * unbounded one (the registry applies extension tools over the built-ins by name; verified against
 * @mariozechner/pi-coding-agent dist/core/agent-session.js `_refreshToolRegistry`).
 *
 * The three bounds (default timeout, ceiling, output cap) and the reasons for them are owned by
 * factory/engines/bash_bounds.py. This file holds no copy: it reads them from the environment the
 * worker launches pi with, and throws when one is missing, so a launch that forgot them cannot
 * silently run unbounded (Silent Fallback).
 */

import { spawn } from "node:child_process";
import type { ExtensionAPI } from "@mariozechner/pi-coding-agent";
import { Type, type Static } from "@sinclair/typebox";

export interface BashBounds {
	defaultTimeoutSeconds: number;
	ceilingTimeoutSeconds: number;
	outputCapChars: number;
}

export const BOUNDS_ENV = {
	defaultTimeoutSeconds: "FACTORY_BASH_DEFAULT_TIMEOUT_SECONDS",
	ceilingTimeoutSeconds: "FACTORY_BASH_CEILING_TIMEOUT_SECONDS",
	outputCapChars: "FACTORY_BASH_OUTPUT_CAP_CHARS",
} as const;

function requirePositiveNumber(env: NodeJS.ProcessEnv, name: string): number {
	const raw = env[name];
	const parsed = Number(raw);
	if (raw === undefined || raw.trim() === "" || !Number.isFinite(parsed) || parsed <= 0) {
		throw new Error(`${name} must be a positive number, got ${JSON.stringify(raw)}; the worker launch sets it from bash_bounds.py`);
	}
	return parsed;
}

export function readBashBounds(env: NodeJS.ProcessEnv = process.env): BashBounds {
	const bounds = {
		defaultTimeoutSeconds: requirePositiveNumber(env, BOUNDS_ENV.defaultTimeoutSeconds),
		ceilingTimeoutSeconds: requirePositiveNumber(env, BOUNDS_ENV.ceilingTimeoutSeconds),
		outputCapChars: requirePositiveNumber(env, BOUNDS_ENV.outputCapChars),
	};
	if (bounds.defaultTimeoutSeconds > bounds.ceilingTimeoutSeconds) {
		throw new Error(`${BOUNDS_ENV.defaultTimeoutSeconds} exceeds ${BOUNDS_ENV.ceilingTimeoutSeconds}`);
	}
	return bounds;
}

export function boundedBashParams(bounds: BashBounds) {
	return Type.Object({
		command: Type.String({ description: "Bash command to execute" }),
		timeout: Type.Optional(
			Type.Number({
				description: `Timeout in seconds. Default ${bounds.defaultTimeoutSeconds}s if omitted; clamped to a ${bounds.ceilingTimeoutSeconds}s ceiling if exceeded.`,
			}),
		),
	});
}

export type BoundedBashArgs = Static<ReturnType<typeof boundedBashParams>>;

interface ResolvedTimeout {
	limitSeconds: number;
	clamped: boolean;
}

/** Default when the model omits a timeout — the 78%-of-calls case #41 measured.
 * Clamp (never reject) an over-ceiling request so it degrades to a bounded
 * wait instead of erroring the tool call. Exported for direct unit testing —
 * this is the branch that matters most and it needs no subprocess to verify. */
export function resolveTimeout(requested: number | undefined, bounds: BashBounds): ResolvedTimeout {
	if (requested === undefined || requested <= 0) {
		return { limitSeconds: bounds.defaultTimeoutSeconds, clamped: false };
	}
	if (requested > bounds.ceilingTimeoutSeconds) {
		return { limitSeconds: bounds.ceilingTimeoutSeconds, clamped: true };
	}
	return { limitSeconds: requested, clamped: false };
}

export interface TruncationResult {
	text: string;
	truncated: boolean;
	droppedChars: number;
}

/** Head+tail truncation with an explicit, accurate marker of what was dropped.
 *
 * A tail-only window (the prior implementation) silently discards the head —
 * exactly where compiler errors and early failures appear — while a
 * head-only window loses the exit-code summary at the end. Splitting the
 * budget keeps both; the caller's own compile errors and its own exit
 * context are never both absent at once.
 *
 * The marker states the real dropped-char and dropped-line counts rather
 * than a vague "truncated" notice: an agent reasoning from a silently
 * partial figure believes it has the whole picture. Stating the loss is
 * what keeps a bounded output from becoming a Silent Fallback.
 */
export function truncateOutput(text: string, capChars: number): TruncationResult {
	if (text.length <= capChars) {
		return { text, truncated: false, droppedChars: 0 };
	}
	const headChars = Math.ceil(capChars / 2);
	const tailChars = capChars - headChars;
	const head = text.slice(0, headChars);
	const tail = tailChars > 0 ? text.slice(-tailChars) : "";
	const middle = text.slice(headChars, text.length - tailChars);
	const droppedChars = middle.length;
	const droppedLines = middle.split("\n").length - 1;

	const marker = `\n...[${droppedChars} chars / ${droppedLines} lines omitted — output exceeded ${capChars}-char cap]...\n`;
	return { text: head + marker + tail, truncated: true, droppedChars };
}

/** Kill the whole process group, not just the direct child.
 *
 * A shell that backgrounds a build tool or spawns a detached listener leaves
 * those descendants in the same process group unless they explicitly
 * detach. `detached: true` at spawn time makes the child its own group
 * leader (pgid === pid); signalling the negative pid reaches the group in
 * one call, same as `bounded_shell.py`'s `os.killpg`.
 */
function killProcessGroup(pid: number): void {
	try {
		process.kill(-pid, "SIGKILL");
	} catch {
		// ESRCH: group already exited — genuine success, not a failure to report.
	}
}

export interface BoundedRunResult {
	stdout: string;
	stderr: string;
	timedOut: boolean;
	exitCode: number | null;
	elapsedSeconds: number;
}

/** Real-subprocess runner, parameterized on an explicit limit so tests can
 * exercise the kill/truncation/orphan-reaping behavior without waiting out
 * the production default or ceiling. */
export function runBounded(command: string, limitSeconds: number): Promise<BoundedRunResult> {
	return new Promise((resolve) => {
		const start = Date.now();
		const child = spawn("bash", ["-c", command], {
			detached: true, // own process group — see killProcessGroup
			stdio: ["ignore", "pipe", "pipe"],
		});

		let stdout = "";
		let stderr = "";
		let timedOut = false;

		const timer = setTimeout(() => {
			timedOut = true;
			if (child.pid) killProcessGroup(child.pid);
		}, limitSeconds * 1000);

		child.stdout?.on("data", (chunk: Buffer) => {
			stdout += chunk.toString("utf-8");
		});
		child.stderr?.on("data", (chunk: Buffer) => {
			stderr += chunk.toString("utf-8");
		});

		child.on("error", (err) => {
			clearTimeout(timer);
			resolve({
				stdout,
				stderr: stderr + `\nFailed to start command: ${err.message}`,
				timedOut: false,
				exitCode: null,
				elapsedSeconds: (Date.now() - start) / 1000,
			});
		});

		child.on("close", (code) => {
			clearTimeout(timer);
			resolve({
				stdout,
				stderr,
				timedOut,
				exitCode: timedOut ? null : code,
				elapsedSeconds: (Date.now() - start) / 1000,
			});
		});
	});
}

export function formatResultText(
	result: BoundedRunResult,
	limitSeconds: number,
	clamped: boolean,
	capChars: number,
): string {
	const stdout = truncateOutput(result.stdout, capChars).text;
	const stderr = truncateOutput(result.stderr, capChars).text;
	const body = [stdout, stderr].filter((section) => section.length > 0).join("\n").trim() || "(no output)";

	if (result.timedOut) {
		const clampNote = clamped ? " (clamped to the ceiling)" : "";
		return (
			`${body}\n\n[Command timed out after ${limitSeconds}s${clampNote} — process group killed. ` +
			`Output above is whatever was captured before the kill.]`
		);
	}
	if (result.exitCode !== 0 && result.exitCode !== null) {
		return `${body}\n\nCommand exited with code ${result.exitCode}`;
	}
	return body;
}

/**
 * Register the bounded `bash` tool. Throws when the bounds are absent from the environment.
 * Prefer engine_tools.ts, which registers it for every pi agent holding the `bash` capability.
 */
export function registerBoundedBashTool(pi: ExtensionAPI, env: NodeJS.ProcessEnv = process.env): void {
	const bounds = readBashBounds(env);
	pi.registerTool({
		name: "bash",
		label: "bash",
		description:
			`Execute a bash command in the current working directory. Returns stdout and stderr. ` +
			`Timeout defaults to ${bounds.defaultTimeoutSeconds}s if not specified, and is clamped to a ` +
			`${bounds.ceilingTimeoutSeconds}s ceiling if a larger value is requested. On timeout, the whole ` +
			`process group is killed and partial output is returned — a timeout is a normal result, not ` +
			`a fatal error.`,
		promptSnippet: "Execute bash commands (ls, grep, find, etc.)",
		parameters: boundedBashParams(bounds),
		async execute(_toolCallId, params) {
			const { limitSeconds, clamped } = resolveTimeout(params.timeout, bounds);
			const result = await runBounded(params.command, limitSeconds);
			return {
				content: [{ type: "text" as const, text: formatResultText(result, limitSeconds, clamped, bounds.outputCapChars) }],
				isError: result.timedOut || (result.exitCode !== null && result.exitCode !== 0),
				details: {
					timedOut: result.timedOut,
					exitCode: result.exitCode,
					timeoutLimitSeconds: limitSeconds,
					clamped,
					elapsedSeconds: result.elapsedSeconds,
				},
			};
		},
	});
}
