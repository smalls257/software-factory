/**
 * Unit + subprocess tests for the bounded bash tool (defect #41).
 *
 * `resolveTimeout` is pure and tested directly. The kill/truncation/orphan
 * behavior is proven with real subprocesses, parameterized on small explicit
 * limits via `runBounded` — process-group killing cannot be proven with a
 * mock, and waiting out the real 180s default/600s ceiling in a test suite
 * is not practical, so those constants are verified separately via
 * `resolveTimeout` while the mechanism is verified with fast real processes.
 */

import { describe, expect, it } from "vitest";
import {
	BOUNDS_ENV,
	type BashBounds,
	formatResultText,
	readBashBounds,
	registerBoundedBashTool,
	resolveTimeout,
	runBounded,
	truncateOutput,
} from "./bounded_bash.js";

// Deliberately unlike production numbers: proves the code uses what it is given, not a baked-in value.
const BOUNDS: BashBounds = { defaultTimeoutSeconds: 7, ceilingTimeoutSeconds: 70, outputCapChars: 300 };
const DEFAULT_TIMEOUT_SECONDS = BOUNDS.defaultTimeoutSeconds;
const CEILING_TIMEOUT_SECONDS = BOUNDS.ceilingTimeoutSeconds;
const OUTPUT_CAP_CHARS = BOUNDS.outputCapChars;
const VALID_ENV = {
	[BOUNDS_ENV.defaultTimeoutSeconds]: "7",
	[BOUNDS_ENV.ceilingTimeoutSeconds]: "70",
	[BOUNDS_ENV.outputCapChars]: "300",
};

// ── resolveTimeout: default + ceiling contract ──────────────────────────────

describe("resolveTimeout", () => {
	it("defaults to DEFAULT_TIMEOUT_SECONDS when the model omits a timeout", () => {
		expect(resolveTimeout(undefined, BOUNDS)).toEqual({ limitSeconds: DEFAULT_TIMEOUT_SECONDS, clamped: false });
	});

	it("defaults when the model supplies a non-positive timeout", () => {
		expect(resolveTimeout(0, BOUNDS)).toEqual({ limitSeconds: DEFAULT_TIMEOUT_SECONDS, clamped: false });
		expect(resolveTimeout(-5, BOUNDS)).toEqual({ limitSeconds: DEFAULT_TIMEOUT_SECONDS, clamped: false });
	});

	it("honors a model-supplied timeout under the ceiling", () => {
		expect(resolveTimeout(45, BOUNDS)).toEqual({ limitSeconds: 45, clamped: false });
	});

	it("clamps a model-supplied timeout over the ceiling", () => {
		expect(resolveTimeout(CEILING_TIMEOUT_SECONDS + 400, BOUNDS)).toEqual({
			limitSeconds: CEILING_TIMEOUT_SECONDS,
			clamped: true,
		});
	});

	it("honors a timeout exactly at the ceiling without marking it clamped", () => {
		expect(resolveTimeout(CEILING_TIMEOUT_SECONDS, BOUNDS)).toEqual({ limitSeconds: CEILING_TIMEOUT_SECONDS, clamped: false });
	});
});

// ── runBounded: real subprocess behavior ────────────────────────────────────

describe("runBounded", () => {
	it("leaves a fast command unaffected", async () => {
		const result = await runBounded("echo hello", 5);
		expect(result.timedOut).toBe(false);
		expect(result.exitCode).toBe(0);
		expect(result.stdout.trim()).toBe("hello");
	});

	it("kills a command exceeding the limit and returns partial output", async () => {
		// Print immediately, then hang well past the 1s limit.
		const result = await runBounded("echo partial-output; sleep 10", 1);
		expect(result.timedOut).toBe(true);
		expect(result.exitCode).toBeNull();
		expect(result.stdout).toContain("partial-output");
	}, 15_000);

	it("kills the whole process group, not just the direct child", async () => {
		// Background a long sleep from inside the bash -c child, record its pid,
		// then confirm that pid is dead after the parent is killed on timeout.
		// If only the direct child were killed, this grandchild would survive —
		// the exact orphaned-process pattern task #40 was burned by.
		const marker = `/tmp/bounded-bash-test-child-pid-${Date.now()}-${Math.random().toString(36).slice(2)}`;
		const result = await runBounded(`sleep 10 & echo $! > ${marker}; sleep 10`, 1);
		expect(result.timedOut).toBe(true);

		const { readFileSync, unlinkSync } = await import("node:fs");
		const childPid = Number(readFileSync(marker, "utf-8").trim());
		unlinkSync(marker);

		// process.kill(pid, 0) throws ESRCH if the process is gone.
		let stillAlive = true;
		try {
			process.kill(childPid, 0);
		} catch {
			stillAlive = false;
		}
		expect(stillAlive).toBe(false);
	}, 15_000);

	it("honors an explicit timeout shorter than the default, not the default", async () => {
		const start = Date.now();
		const result = await runBounded("sleep 10", 1);
		const elapsedSeconds = (Date.now() - start) / 1000;
		expect(result.timedOut).toBe(true);
		// Must be killed near the 1s limit, nowhere close to DEFAULT_TIMEOUT_SECONDS (180s).
		expect(elapsedSeconds).toBeLessThan(5);
	}, 15_000);
});

// ── truncateOutput: head+tail truncation with an explicit, accurate marker ─

describe("truncateOutput", () => {
	it("leaves output under the cap completely untouched", () => {
		const text = "short output\nwith a couple lines\n";
		const result = truncateOutput(text, 4000);
		expect(result.text).toBe(text);
		expect(result.truncated).toBe(false);
		expect(result.droppedChars).toBe(0);
	});

	it("leaves output exactly at the cap untouched", () => {
		const text = "x".repeat(100);
		const result = truncateOutput(text, 100);
		expect(result.text).toBe(text);
		expect(result.truncated).toBe(false);
	});

	it("keeps both the head and the tail when truncating, not just one end", () => {
		// Head carries early compiler errors; tail carries the failure summary
		// and exit context. A head-only or tail-only window loses one of them.
		const head = "HEAD-MARKER-COMPILER-ERROR";
		const tail = "TAIL-MARKER-EXIT-SUMMARY";
		const middle = "x".repeat(10_000);
		const text = head + middle + tail;

		const result = truncateOutput(text, 200);

		expect(result.truncated).toBe(true);
		expect(result.text).toContain(head);
		expect(result.text).toContain(tail);
	});

	it("states an accurate count of dropped chars and lines in the marker", () => {
		const middleLines = Array.from({ length: 50 }, (_, i) => `dropped-line-${i}`).join("\n");
		const text = "HEAD" + "\n" + middleLines + "\n" + "TAIL";
		const cap = 20;

		const result = truncateOutput(text, cap);

		expect(result.truncated).toBe(true);
		expect(result.droppedChars).toBeGreaterThan(0);
		// The marker must state the real dropped-char count, not a vague notice —
		// a silently-partial figure is what turns truncation into a Silent Fallback.
		expect(result.text).toContain(`${result.droppedChars}`);
		expect(result.text).toMatch(/\d+ lines? omitted/);
	});

	it("respects a configurable cap smaller than the module default", () => {
		const text = "a".repeat(500);
		const result = truncateOutput(text, 50);
		expect(result.truncated).toBe(true);
		expect(result.text.length).toBeLessThan(text.length);
	});

	it("respects a configurable cap larger than the module default", () => {
		const text = "b".repeat(OUTPUT_CAP_CHARS + 500);
		// Under a raised cap, this same text is untouched — proves the cap is a
		// parameter, not a hardcoded constant baked into the function.
		const result = truncateOutput(text, OUTPUT_CAP_CHARS + 1000);
		expect(result.truncated).toBe(false);
	});
});

// ── formatResultText: message naming the limit that applied ────────────────

describe("formatResultText", () => {
	it("names the limit and mentions the process group kill on timeout", () => {
		const text = formatResultText(
			{ stdout: "partial", stderr: "", timedOut: true, exitCode: null, elapsedSeconds: 1.2 },
			1,
			false,
			BOUNDS.outputCapChars,
		);
		expect(text).toContain("partial");
		expect(text).toContain("timed out after 1s");
		expect(text).toContain("process group killed");
	});

	it("notes when the applied limit was clamped from a larger request", () => {
		const text = formatResultText(
			{ stdout: "", stderr: "", timedOut: true, exitCode: null, elapsedSeconds: 600 },
			CEILING_TIMEOUT_SECONDS,
			true,
			BOUNDS.outputCapChars,
		);
		expect(text).toContain("clamped to the ceiling");
	});

	it("reports a non-zero exit code without implying a timeout", () => {
		const text = formatResultText(
			{ stdout: "", stderr: "boom", timedOut: false, exitCode: 1, elapsedSeconds: 0.1 },
			180,
			false,
			BOUNDS.outputCapChars,
		);
		expect(text).toContain("exited with code 1");
		expect(text).not.toContain("timed out");
	});

	it("truncates a runaway stdout with a head+tail marker, independent of timeout status", () => {
		const head = "COMPILE-ERROR-AT-START";
		const tail = "FINAL-SUMMARY-AT-END";
		const stdout = head + "z".repeat(50_000) + tail;

		const text = formatResultText({ stdout, stderr: "", timedOut: false, exitCode: 0, elapsedSeconds: 3 }, 180, false, 4000);

		expect(text).toContain(head);
		expect(text).toContain(tail);
		expect(text).toMatch(/chars? .*omitted|omitted.*chars?/);
	});

	it("reports both the timeout and the truncation when a command times out AND overruns the output cap", () => {
		const stdout = "START-".padEnd(50_000, "s") + "-END";
		const text = formatResultText(
			{ stdout, stderr: "", timedOut: true, exitCode: null, elapsedSeconds: 12 },
			5,
			false,
			BOUNDS.outputCapChars,
		);

		// Both reasons must survive together — a command that both times out and
		// overruns must still report both, not just whichever cap fired last.
		expect(text).toContain("timed out after 5s");
		expect(text).toContain("process group killed");
		expect(text).toMatch(/omitted/);
		expect(text).toContain("START-");
		expect(text).toContain("-END");
	});
});

// ── readBashBounds / registration: fail loudly, no fallback defaults ───────

describe("readBashBounds", () => {
	it("reads the three numbers from the environment", () => {
		expect(readBashBounds(VALID_ENV)).toEqual(BOUNDS);
	});

	it.each(Object.values(BOUNDS_ENV))("throws naming %s when it is absent", (name) => {
		const { [name]: _removed, ...env } = VALID_ENV;
		expect(() => readBashBounds(env)).toThrow(name);
	});

	it("throws on a malformed value instead of defaulting", () => {
		expect(() => readBashBounds({ ...VALID_ENV, [BOUNDS_ENV.outputCapChars]: "lots" })).toThrow(/positive number/);
	});

	it("throws when the default exceeds the ceiling", () => {
		expect(() => readBashBounds({ ...VALID_ENV, [BOUNDS_ENV.defaultTimeoutSeconds]: "71" })).toThrow(/exceeds/);
	});
});

describe("registerBoundedBashTool", () => {
	it("refuses to register when the bounds are absent", () => {
		const pi = { registerTool: () => { throw new Error("registered unbounded"); } };
		expect(() => registerBoundedBashTool(pi as never, {})).toThrow(BOUNDS_ENV.defaultTimeoutSeconds);
	});
});
