/**
 * PI Extension: engine tools shared by every pi agent.
 *
 * Replaces pi's unbounded native `bash` with the bounded one (defect #41) for any agent whose
 * launch loads this extension; the launch loads it only when the agent holds the `bash`
 * capability, so a reviewer without bash gains no shell. Bounds come from the environment
 * (factory/engines/bash_bounds.py) and registration throws when they are absent, so the
 * alternative to "bounded" is "does not start", never "silently unbounded".
 */

import type { ExtensionAPI } from "@mariozechner/pi-coding-agent";
import { registerBoundedBashTool } from "./common/bounded_bash.js";

export default function engineToolsExtension(pi: ExtensionAPI): void {
	registerBoundedBashTool(pi);
}
