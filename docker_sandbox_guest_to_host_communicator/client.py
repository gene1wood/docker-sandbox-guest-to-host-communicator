import argparse
import http.client
import json
import socket
import sys
import urllib.error
import urllib.request

from .config import load_config


class _IPv4HTTPConnection(http.client.HTTPConnection):
    """HTTPConnection that resolves hostnames to IPv4 only, avoiding slow IPv6 fallback."""
    def connect(self):
        addrs = socket.getaddrinfo(self.host, self.port, socket.AF_INET, socket.SOCK_STREAM)
        if not addrs:
            raise OSError(f"no IPv4 address found for {self.host}")
        self.sock = socket.create_connection(addrs[0][4], self.timeout)


class _IPv4HTTPHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_IPv4HTTPConnection, req)


def _read_stdin_json() -> dict:
    """Return parsed JSON from stdin when piped; empty dict when stdin is a terminal or empty."""
    if sys.stdin.isatty():
        return {}
    raw = sys.stdin.readline().strip()
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"error: invalid JSON on stdin: {e}", file=sys.stderr)
        sys.exit(1)


def send(action: str, args: dict = None, url: str = None, timeout: float = 5.0) -> None:
    """POST a fire-and-forget action to the host daemon."""
    if url is None:
        cfg = load_config()
        url = f"http://{cfg.host}:{cfg.port}/"

    data = json.dumps({"action": action, "args": args or {}}).encode()
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    opener = urllib.request.build_opener(_IPv4HTTPHandler)
    try:
        opener.open(req, timeout=timeout)
    except urllib.error.URLError as e:
        raise ConnectionError(f"daemon not reachable at {url}: {e.reason}")
    except OSError as e:
        raise ConnectionError(f"daemon not reachable at {url}: {e}")


def cli_main() -> None:
    parser = argparse.ArgumentParser(
        prog="sandbox-comm",
        description="Send a fire-and-forget action to the host sandbox-comm daemon",
    )
    parser.add_argument(
        "--url",
        help="Daemon URL, e.g. http://host.docker.internal:9999/ (overrides SANDBOX_COMM_URL and config)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Connection timeout in seconds (default: 5)",
    )

    sub = parser.add_subparsers(dest="action", required=True)

    # ping
    sub.add_parser("ping", help="Check daemon is alive")

    # notify
    p_notify = sub.add_parser("notify", help="Show a desktop notification on the host")
    p_notify.add_argument("--title", default=None, help="Notification title (overrides stdin JSON 'title')")
    p_notify.add_argument("--body", default=None, help="Notification body (overrides stdin JSON 'message')")

    # play
    sub.add_parser("play", help="Trigger audio playback on the host")

    # exec
    p_exec = sub.add_parser("exec", help="Run a command on the host (must be in allowlist)")
    p_exec.add_argument("cmd", nargs=argparse.REMAINDER, help="Command and arguments")

    args = parser.parse_args()
    stdin_data = _read_stdin_json()

    if args.action == "ping":
        action_args = {}
    elif args.action == "notify":
        title = args.title or stdin_data.get("title") or "Sandbox"
        body = args.body or stdin_data.get("message")
        if not body:
            print("error: body required via --body or stdin JSON 'message' field", file=sys.stderr)
            sys.exit(1)
        action_args = {"title": title, "body": body}
    elif args.action == "play":
        action_args = {}
    elif args.action == "exec":
        env = {k.upper(): str(v) for k, v in stdin_data.items()}
        action_args = {"cmd": args.cmd, "env": env}
    else:
        parser.print_help()
        sys.exit(1)

    try:
        send(args.action, action_args, url=args.url or None, timeout=args.timeout)
    except ConnectionError as e:
        print(f"error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    cli_main()
