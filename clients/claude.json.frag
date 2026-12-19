// Trusted standalone TCP only. Inject the environment placeholder privately.
"Wolfram": {
  "type": "http",
  "url": "http://127.0.0.1:8765/mcp",
  "headers": {"Authorization": "Bearer ${MCP_PROXY_AUTH_TOKEN}"}
}
