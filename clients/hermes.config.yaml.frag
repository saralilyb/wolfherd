# Trusted standalone TCP only. Inject the environment placeholder privately.
mcp_servers:
  wolfram:
    url: http://127.0.0.1:8765/mcp
    headers:
      Authorization: "Bearer ${MCP_PROXY_AUTH_TOKEN}"
    enabled: true
