# Stdio-only clients

For a trusted standalone TCP client, use a stdio shim with an injected bearer.
Clients governed by a broker should connect to the broker with their own
credentials. The upstream bearer belongs only to the broker and Wolfherd.

```yaml
command: uvx
env:
  API_ACCESS_TOKEN: "${MCP_PROXY_AUTH_TOKEN}"
args:
  - --with
  - mcp==1.30.0
  - --from
  - mcp-proxy==0.15.2
  - mcp-proxy
  - --transport
  - streamablehttp
  - http://127.0.0.1:8765/mcp
```

Generate the current template with `bin/wolfherd client stdio-shim`.
The shim relays to the shared kernel without starting another Wolfram instance.
