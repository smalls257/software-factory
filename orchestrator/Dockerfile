# ── Stage 1: build ────────────────────────────────────────────────────────────
FROM mcr.microsoft.com/dotnet/sdk:9.0@sha256:1dfdb27e9c2c345cb598925ccf6b13719ecfebea8467bd4745c23a3c108cdf84 AS build
WORKDIR /src

COPY NuGet.config .
COPY FactoryOrchestrator.sln .
COPY src/ src/

RUN dotnet publish src/FactoryOrchestrator.Api/FactoryOrchestrator.Api.csproj \
    -c Release \
    -o /app/publish

# ── Stage 2: runtime ──────────────────────────────────────────────────────────
FROM mcr.microsoft.com/dotnet/aspnet:9.0@sha256:22db800f670f4c21327f463df2a0bc8f0947b44f58c13e582ab4ed7e34310f3e AS runtime
WORKDIR /app

# Python + Docker CLI needed by TerminalController (pty_wrap.py + spawning agent containers)
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    ca-certificates \
    curl \
    gnupg \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /tmp/key.asc \
    && gpg --show-keys --with-colons /tmp/key.asc | awk -F: '/^fpr/{print $10}' | grep -qx 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 \
    && gpg --dearmor -o /etc/apt/keyrings/docker.gpg < /tmp/key.asc \
    && rm /tmp/key.asc \
    && chmod a+r /etc/apt/keyrings/docker.gpg \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/debian $(. /etc/os-release && echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/docker.list \
    && apt-get update && apt-get install -y --no-install-recommends docker-ce-cli \
    && rm -rf /var/lib/apt/lists/*

COPY --from=build /app/publish .

# ASP.NET Core listens on 8080 in containers by default (ASPNETCORE_HTTP_PORTS)
EXPOSE 8080

ENTRYPOINT ["dotnet", "FactoryOrchestrator.Api.dll"]
