# Node.js comes from the official image (pinned by digest) rather than a NodeSource setup script piped into
# bash as root: the script is fetched at build time and can change without any diff here (security sweep F-19).
FROM node:22-bookworm-slim@sha256:bb1bfa8eeb0ecbb463fc52f1b689d147b73f53cc57ab6cf0d22eb27504e27070 AS node-runtime

FROM mcr.microsoft.com/dotnet/sdk:9.0@sha256:1dfdb27e9c2c345cb598925ccf6b13719ecfebea8467bd4745c23a3c108cdf84

# System tools
RUN apt-get update && apt-get install -y \
    git \
    curl \
    jq \
    unzip \
    bzip2 \
    libgomp1 \
    ripgrep \
    fd-find \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/bin/fdfind /usr/local/bin/fd

# pi's grep and find tools shell out to rg and fd. PI_OFFLINE stops pi from downloading them,
# so without these packages every agent's search tools fail at call time. Fail the build instead.
RUN rg --version && fd --version

# Node.js — for off-the-shelf MCP servers and the optional CLI engine
COPY --from=node-runtime /usr/local/bin/node /usr/local/bin/node
COPY --from=node-runtime /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

# PI coding agent — version comes from docker/PI_VERSION (build context is
# factory/, see the COPY note below), the single source of truth shared with
# the other sandbox images and the integration test guard
# (factory/tests/test_pi_version_pin.py). Originally pinned to 0.57.1 because
# 0.66.1+ has a custom-provider auth regression; do not hardcode a version
# literal here — that duplication is exactly how production and the
# integration tests drifted apart (tracker #27).
COPY docker/PI_VERSION /tmp/pi-version
RUN npm install -g @mariozechner/pi-coding-agent@$(cat /tmp/pi-version)

# python → python3 symlink (MCP extensions invoke 'python')
RUN ln -s /usr/bin/python3 /usr/local/bin/python

# Python packages required by factory MCP servers
COPY docker/mcp-runtime-requirements.txt /tmp/mcp-runtime-requirements.txt
RUN apt-get update && apt-get install -y python3-pip && rm -rf /var/lib/apt/lists/* \
    && python3 -m pip install --no-cache-dir --break-system-packages -r /tmp/mcp-runtime-requirements.txt

# Factory Python package — MCP servers run via stdio inside the container.
# We copy the source into /opt/factory_pkg/factory/ so that
# PYTHONPATH=/opt/factory_pkg makes `import factory` resolve correctly.
# Build context must be factory/ (docker build -f docker/Dockerfile -t ... .)
COPY . /opt/factory_pkg/factory/
ENV PYTHONPATH=/opt/factory_pkg

# Non-root user — agent processes never run as root inside the container;
# some provider CLIs additionally refuse to start with root privileges.
RUN useradd -m -s /bin/bash agent

# Optional CLI engine, installed from an npm package named at build time (`--build-arg
# CLI_ENGINE_PACKAGE=...`); no engine vendor is named in this file. Empty installs nothing.
ARG CLI_ENGINE_PACKAGE=
RUN if [ -n "$CLI_ENGINE_PACKAGE" ]; then npm install -g "$CLI_ENGINE_PACKAGE"; fi

# Git identity for agent commits
RUN git config --global user.name "Software Factory" \
    && git config --global user.email "agent@noreply.github.com"

# Pre-create NuGet cache dir (readable by agent user)
RUN mkdir -p /root/.nuget/packages && chmod 755 /root/.nuget/packages

# Entrypoint clones the repo on startup when REPO_URL is set
COPY docker/entrypoint.sh /entrypoint.sh
COPY docker/warm_mcp_cache.py /warm_mcp_cache.py
RUN chmod +x /entrypoint.sh

WORKDIR /workspace
RUN chown agent:agent /workspace

USER agent
ENV HOME=/home/agent

# Install pi-mcp-adapter so MCP server configs in .pi/mcp.json are bridged
# as PI tools. npm prefix is redirected to ~/npm so the agent user can write there.
# Version is pinned so warm_mcp_cache.py's hash computation stays in sync — if
# you bump this, also update compute_server_hash() in docker/warm_mcp_cache.py.
ARG INSTALL_MCP_ADAPTER=true
RUN if [ "$INSTALL_MCP_ADAPTER" = "true" ]; then \
      mkdir -p /home/agent/npm && \
      npm config set prefix /home/agent/npm && \
      pi install npm:pi-mcp-adapter@2.4.0; \
    fi
ENV PATH="/home/agent/npm/bin:${PATH}"
# Prevent PI from checking npm registry for package updates at each startup.
# This keeps warm_mcp_cache.py's hash in sync with the installed version.
ENV PI_OFFLINE=true

ENTRYPOINT ["/entrypoint.sh"]
CMD ["tail", "-f", "/dev/null"]
