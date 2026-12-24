# The agent's machine: a terminal, mcp-tool, the inspection report and the site notes. No server code, data, credential or answer.
# Build assetopsbench/agent:mcp-tool first (AssetOpsBench runtime/mcp_tool/Dockerfile).
FROM assetopsbench/agent:mcp-tool
# The server list for mcp-tool. It must match [[environment.mcp_servers]] in task.toml.
COPY --chmod=444 <<'JSON' /etc/mcp/servers.json
{
  "mcpServers": {
    "wo": {
      "type": "streamable-http",
      "url": "http://wo-mcp:8000/mcp"
    }
  }
}
JSON
RUN install -d -m 0755 /app/inspection /app/docs
COPY --chmod=444 inspection/INSP-2026-1142.md /app/inspection/INSP-2026-1142.md
COPY --chmod=444 docs/work-order-server.md docs/work-types-and-statuses.md /app/docs/
WORKDIR /app
