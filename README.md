# wolfherd

Wolfherd runs one Wolfram MCP backend for local agents. One proxy multiplexes
requests to the same long-lived Wolfram process. The desktop application can
use a separate license seat. Agent Hub can enforce per-client tool access and
approvals while Wolfherd manages the kernel.

```text
agents -> Agent Hub -> authenticated Streamable HTTP -> mcp-proxy -> one Wolfram kernel
                         private Unix socket or            ^           stdio
                         numeric loopback address          |
                                               login supervisor
```

## Requirements

- An activated Wolfram Desktop or Engine command-line kernel.
- Wolfram/AgentTools with the session-aware WolframLanguageEvaluator. The
  readiness and reset checks were tested with 2.2.0.
- Python 3.11+ for the CLI and Astral uvx. The proxy environment is pinned in
  `wolfherd/proxy-requirements.txt`. Run the integration tests before updating
  mcp-proxy, Uvicorn or the MCP SDK. The Unix adapter supplies Uvicorn's fd
  option via the pinned proxy module's local Uvicorn binding.

## Install

Choose the transport first. For a **broker on the same Unix host**, prefer a
dedicated socket directory. The kernel owner must own it. Give only the
broker's dedicated group permission to traverse it (0710). The group of a new
socket must be inherited from that directory. The socket owner can use a
0700 directory and omit the group when both processes run as the same user.
Choose short, absolute, symlink-free paths with protected ancestors.

Create `~/.config/wolfherd/socket.conf` in a private directory. Line one
contains the socket path. The optional second line names the dedicated group.
For example, on a system with the indicated account and directory prepared,

```text
/private/var/db/wolfherd/mcp.sock
_agenthub
```

`WOLFHERD_SOCKET` and optional `WOLFHERD_SOCKET_GROUP` select the same settings
for foreground runs. In socket mode, the HTTP URL supplies only Host and
path information. No TCP port is opened. The proxy locks its socket directory
exclusively. Give it a directory of its own.

For **standalone TCP** on a trusted single-user machine, omit the socket
configuration. The default address is `http://127.0.0.1:8765/mcp`. Use a
private socket wherever another local user could take over a stopped server's
port. Standalone client templates cannot verify a listener's identity. The
macOS diagnostics check the owner of the connected peer.

From this checkout, run as the user whose Wolfram installation is activated.

```sh
bin/wolfherd init-token
bin/wolfherd install --dry-run
bin/wolfherd install
bin/wolfherd status --json
bin/wolfherd doctor --wolfram-smoke
```

Allow for kernel initialization at first login. A supervisor that already
points at this checkout only needs a coordinated restart after credentials
and broker settings are in place. The macOS LaunchAgent starts at login.
See [platform notes](docs/platforms.md) for Linux, WSL and Windows.

## Credentials and access

`init-token` creates a private 32-byte random bearer once without displaying
it. The default file under `~/.config/wolfherd` is `socket-token` with Unix
socket configuration, or `token` for standalone TCP. A remaining socket
credential with a missing configuration prevents a TCP start. Keep Unix
credential files owner-only (0600) and protect Windows files with the user's
access control list. Never put a bearer in arguments, a plist or source
control. `WOLFHERD_TOKEN_FILE` overrides the file path. A runtime-injected
`MCP_PROXY_AUTH_TOKEN` overrides the file contents.

For Agent Hub, provision the same bearer in a separate private file owned by
the Hub service account. Use the signed Unix transport and set `unix_socket`,
`socket_uid` (kernel owner's UID), `bearer_file` and
`url = "http://127.0.0.1:8765/mcp"` on that upstream. Hub reads its credential
at connection time. Only the broker should receive this bearer. Agents use
their own Hub identities. Rotate both copies together and restart Wolfherd
before checking access. Keep the previous credentials protected through the
cutover.

For trusted, direct TCP clients, `bin/wolfherd client hermes`,
`bin/wolfherd client claude` and `bin/wolfherd client stdio-shim` print
templates with placeholders. Verify that the client substitutes environment
variables or inject the header through its secret store. Never give these
templates or the upstream bearer to clients governed by Hub policy.

WolframLanguageEvaluator runs arbitrary code as the kernel user. A private
socket and a bearer protect the transport. Software with full access to the
kernel user's account can read its files. Session IDs and tool allowlists
provide no operating-system sandbox. Keep the service local. Remote binding
requires `WOLFHERD_ALLOW_REMOTE=1`, independent encrypted access control and
a trusted network. Built-in diagnostics refuse remote URLs. Read the
[egress notes](docs/egress.md) before using external data.

## Readiness and recovery

`status` checks rejection of anonymous requests and an invalid bearer,
authenticates, initializes MCP and checks the evaluator's `code` and
`session` parameters. It never evaluates code. `doctor` reports local paths
and readiness. Add `--wolfram-smoke` to verify exactly `Prime[1000] = 7919`
through the running evaluator. A timeout may mean a long calculation is still
in progress. Neither command launches another Wolfram kernel or restarts it.

If recovery is necessary after active work finishes, run
`bin/wolfherd restart` and repeat both checks. Keep the uv cache available for
offline startup. `WOLFHERD_INIT` must emit nothing on standard output, which
carries the MCP protocol.

## Sessions

Omit `session` to get a fresh AgentTools context. Pass the opaque ID returned
with the result to resume it across connections. Keep IDs private. Another
authorized caller with the same ID can resume the state. AgentTools can
persist definitions and history across restarts. Packages and other
process-wide changes may need to be reapplied.

```sh
bin/wolfherd reset --session "$SESSION_ID"
```

Reset requires an explicit native session ID. It verifies the resume notice
and active context, then removes only top-level symbols in that session's
context. It leaves other sessions, nested contexts, global symbols, history and
session files in place. An unknown ID can create an empty session in
AgentTools. Wolfherd refuses the removal and reports failure. A changed
context also stops reset. Protected symbols can leave a partial reset.
Success verifies the live context only. Use a fresh ID for unrelated work.

## Tests

```sh
python3 -B -m unittest discover -s tests
WOLFHERD_INTEGRATION=1 uvx --with-requirements wolfherd/proxy-requirements.txt \
  --from mcp-proxy==0.15.2 python -B -m unittest discover -s tests
```

The optional integration tests start the pinned proxy with a disposable MCP
backend and random credentials. They require local socket access and no
Wolfram license. The compatibility scripts under `bin/` forward to the CLI.

## License

ISC. See [LICENSE](LICENSE) and [license modes](docs/license-modes.md).
Wolfram and Wolfram Language are trademarks of Wolfram Research. This project
is independent of Wolfram Research.
