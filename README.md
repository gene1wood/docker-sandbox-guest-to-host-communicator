# sandbox-comm

Trigger host actions from inside a micro-VM sandbox or Docker container by sending HTTP requests to a daemon running on the host.

The guest sends a JSON POST request to `http://host.docker.internal:PORT/`. The host daemon receives it and executes the requested action (desktop notification, shell command, etc.).

## Why HTTP?

Unix domain sockets require both ends to be in the same kernel — they don't work across virtiofs/9p filesystem boundaries used by micro-VM sandboxes. vsock requires explicit hypervisor support. HTTP over TCP works universally: the sandbox proxy routes connections to `host.docker.internal` to the host's localhost, and the only requirement is opening the port in the sandbox network policy.

## Installation

On the **host**:
```bash
pip install docker-sandbox-guest-to-host-communicator
```

On the **guest** (sandbox or container), either install the same package or copy
`docker_sandbox_guest_to_host_communicator/client.py` — it has zero non-stdlib dependencies.

## Quick start

1. Open the port in the sandbox network policy (run on the **host**):
   ```bash
   sbx policy allow network -g "localhost:9999"
   ```

2. Optionally create a config file (the `SANDBOX_COMM_URL` env var works too):
   ```bash
   mkdir -p ~/.config/sandbox-comm
   cat > ~/.config/sandbox-comm/config.toml <<EOF
   port = 9999
   allowed_commands = ["make", "git", "npm"]
   log_level = "INFO"
   EOF
   ```

3. Start the host daemon:
   ```bash
   sandbox-comm-daemon
   # or: python -m docker_sandbox_guest_to_host_communicator.daemon
   ```

4. From the guest:
   ```bash
   sandbox-comm ping
   sandbox-comm notify --title "Build" --body "Tests passed"
   sandbox-comm play
   sandbox-comm exec make test

   # To use a different URL either set SANDBOX_COMM_URL or use the --url argument 
   export SANDBOX_COMM_URL=http://host.docker.internal:9999
   sandbox-comm --url http://host.docker.internal:9999 ping
   ```

## Actions

| Action | Args | Description |
|--------|------|-------------|
| `ping` | — | No-op, confirms the daemon is reachable |
| `notify` | `--title TEXT --body TEXT` | Show a desktop notification via `notify-send` |
| `play` | — | Play an audio file on the host (file configured on the daemon) |
| `exec` | `CMD [ARGS...]` | Run a command on the host (must be in `allowed_commands`) |

`notify` and `exec` also accept JSON piped on stdin (Claude Code hook format):

```bash
echo '{"title":"Permission needed","message":"Claude needs Bash access"}' \
  | sandbox-comm notify

echo '{"session_id":"abc","cwd":"/tmp"}' \
  | sandbox-comm exec make test   # JSON fields become env vars: SESSION_ID, CWD, ...
```

### play

The `play` action plays a pre-configured audio file on the host. The guest only triggers it — the file path is set on the daemon side via `--sound-file` or `sound_file` in the config:

```bash
# Start the daemon on the host with a sound file
sandbox-comm-daemon --sound-file /usr/share/sounds/freedesktop/stereo/complete.oga

# Trigger playback from the guest
sandbox-comm play
```

The daemon tries these players in order: `paplay`, `aplay`, `mpg123`, `ffplay`.

## Docker usage

```bash
docker run -e SANDBOX_COMM_URL=http://host.docker.internal:9999 \
  my-image sandbox-comm notify --body "done"
```

## Running as a systemd service

### User service (recommended for desktop use)

```bash
cp systemd/sandbox-comm.service ~/.config/systemd/user/sandbox-comm.service

# Edit the port if needed (default: 9999)

systemctl --user daemon-reload
systemctl --user enable --now sandbox-comm
systemctl --user status sandbox-comm

# Logs
journalctl --user -u sandbox-comm -f
```

### System service (headless / multi-user)

```bash
useradd -r -s /sbin/nologin sandbox-comm
cp systemd/sandbox-comm-system.service /etc/systemd/system/sandbox-comm.service

# Edit /etc/systemd/system/sandbox-comm.service to change the port if needed

systemctl daemon-reload
systemctl enable --now sandbox-comm
systemctl status sandbox-comm

# Logs
journalctl -u sandbox-comm -f
```

## UFW

If UFW is running on the host, allow the port (scope it to the virtual interface for tighter control):

```bash
sudo ufw allow 9999/tcp comment "sandbox-comm"
```

## Adding custom actions

Register a new action in `daemon.py` using the `@action` decorator:

```python
from docker_sandbox_guest_to_host_communicator.daemon import action

@action("open_url")
async def _open_url(args: dict) -> None:
    import webbrowser
    webbrowser.open(args["url"])
```

## Config reference

`~/.config/sandbox-comm/config.toml` (or `/etc/sandbox-comm/config.toml`):

```toml
port = 9999                          # daemon listens on this port (0.0.0.0:port)
host = "host.docker.internal"        # client connects here
allowed_commands = ["make", "git"]   # empty list = allow all exec commands
log_level = "INFO"                   # DEBUG, INFO, WARNING, ERROR
`sound_file = "/usr/share/sounds/freedesktop/stereo/complete.oga"  # played by 'play' action
````

The `SANDBOX_COMM_URL` environment variable overrides both `host` and `port`:

```bash
export SANDBOX_COMM_URL=http://host.docker.internal:9999
```

The client URL is resolved in this order, with earlier sources taking precedence:

1. `--url URL` flag on the `sandbox-comm` command
2. `SANDBOX_COMM_URL` environment variable
3. `host` and `port` in the config file
4. `http://host.docker.internal:9999` (built-in default)

The daemon always listens on `0.0.0.0:PORT` and accepts `--port PORT` and `--sound-file PATH` to override config values.
