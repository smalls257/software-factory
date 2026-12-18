"""Real-shaped sandbox toolchains for run state. The paths are deliberately unlike any image path,
so code that falls back to a literal one fails a test instead of passing by coincidence."""

from factory.engines.bash_bounds import bash_bounds_env
from factory.engines.types import EngineToolchain

PI_TOOLCHAIN = EngineToolchain(
    version="test", home="/sbx/home", mcp_adapter="/sbx/npm/mcp-adapter/index.ts", artifact_root="/sbx/artifacts",
)
CLI_TOOLCHAIN = EngineToolchain(version="test", home="/sbx/cli-home", artifact_root="/sbx/cli-artifacts")
RUN_TOOLCHAINS = {"engine_toolchains": {"pi": PI_TOOLCHAIN, "cli": CLI_TOOLCHAIN}}

# Stands in for S8's `bash_bounds_env` while that slice is unmerged: real-shaped, never a vendor setting.
BASH_BOUNDS = bash_bounds_env()
