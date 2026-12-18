import { afterEach, describe, expect, it } from "vitest";
import { BOUNDS_ENV } from "./common/bounded_bash.js";
import engineToolsExtension from "./engine_tools.js";

function recordingPi() {
	const tools: Array<{ name: string; description: string }> = [];
	return { tools, pi: { registerTool: (tool: { name: string; description: string }) => tools.push(tool) } };
}

const saved = { ...process.env };
afterEach(() => {
	process.env = { ...saved };
});

describe("engineToolsExtension", () => {
	it("registers a bounded bash that names the bounds it was launched with", () => {
		Object.assign(process.env, {
			[BOUNDS_ENV.defaultTimeoutSeconds]: "11",
			[BOUNDS_ENV.ceilingTimeoutSeconds]: "22",
			[BOUNDS_ENV.outputCapChars]: "33",
		});
		const { tools, pi } = recordingPi();
		engineToolsExtension(pi as never);
		expect(tools.map((t) => t.name)).toEqual(["bash"]);
		expect(tools[0].description).toContain("defaults to 11s");
		expect(tools[0].description).toContain("22s ceiling");
	});

	it("fails to load, registering nothing, when the launch omitted the bounds", () => {
		for (const name of Object.values(BOUNDS_ENV)) delete process.env[name];
		const { tools, pi } = recordingPi();
		expect(() => engineToolsExtension(pi as never)).toThrow(BOUNDS_ENV.defaultTimeoutSeconds);
		expect(tools).toEqual([]);
	});
});
