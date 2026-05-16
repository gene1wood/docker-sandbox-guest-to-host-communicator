import asyncio
import json
import logging
import os
import signal
from typing import Any, Callable, Coroutine, Dict

from .config import load_config, Config

log = logging.getLogger(__name__)

ACTIONS: Dict[str, Callable[..., Coroutine[Any, Any, None]]] = {}
_config: Config = None  # set at startup


def action(name: str):
    def decorator(fn):
        ACTIONS[name] = fn
        return fn
    return decorator


@action("ping")
async def _ping(args: dict) -> None:
    log.info("ping received")


@action("notify")
async def _notify(args: dict) -> None:
    title = args.get("title", "Sandbox")
    body = args.get("body", "")
    try:
        proc = await asyncio.create_subprocess_exec("notify-send", title, body)
        await proc.wait()
        log.info("notify: sent '%s'", body)
    except FileNotFoundError:
        log.warning("notify: notify-send not found on host")


@action("play")
async def _play(args: dict) -> None:
    file = _config.sound_file
    if not file:
        log.warning("play: no sound_file configured")
        return
    for player in ("paplay", "aplay", "mpg123", "ffplay"):
        try:
            proc = await asyncio.create_subprocess_exec(player, file)
            await proc.wait()
            log.info("play: played '%s' via %s", file, player)
            return
        except FileNotFoundError:
            continue
    log.warning("play: no audio player found (tried paplay, aplay, mpg123, ffplay)")


@action("exec")
async def _exec(args: dict) -> None:
    cmd = args.get("cmd", [])
    if not cmd:
        log.warning("exec: empty cmd, ignoring")
        return
    executable = cmd[0]
    if _config.allowed_commands and executable not in _config.allowed_commands:
        log.warning("exec: '%s' not in allowed_commands, dropping", executable)
        return
    env = {**os.environ, **args.get("env", {})}
    proc = await asyncio.create_subprocess_exec(*cmd, env=env)
    returncode = await proc.wait()
    log.info("exec: %s exited %d", cmd, returncode)


def _write_response(writer: asyncio.StreamWriter, status: int, body: bytes) -> None:
    writer.write(
        f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
        + body
    )


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    peer = writer.get_extra_info("peername") or "guest"
    try:
        # Parse request line
        request_line = await asyncio.wait_for(reader.readline(), timeout=10)
        parts = request_line.decode().split()
        if len(parts) < 2 or parts[0] != "POST":
            _write_response(writer, 405, b"Method Not Allowed")
            return

        # Parse headers
        headers = {}
        while True:
            line = await asyncio.wait_for(reader.readline(), timeout=5)
            if line in (b"\r\n", b"\n", b""):
                break
            if b":" in line:
                name, _, value = line.decode().partition(":")
                headers[name.lower().strip()] = value.strip()

        # Read body
        content_length = int(headers.get("content-length", 0))
        body = (
            await asyncio.wait_for(reader.readexactly(content_length), timeout=10)
            if content_length
            else b""
        )

        try:
            req = json.loads(body)
        except json.JSONDecodeError as e:
            log.warning("bad JSON from %s: %s", peer, e)
            _write_response(writer, 400, b"Bad Request")
            return

        act_name = req.get("action")
        handler = ACTIONS.get(act_name)
        if handler is None:
            log.warning("unknown action '%s' from %s", act_name, peer)
            _write_response(writer, 400, b"Unknown action")
            return

        args = req.get("args", {})
        log.debug("dispatching action '%s' args=%s", act_name, args)
        await handler(args)
        _write_response(writer, 200, b"OK")

    except asyncio.TimeoutError:
        log.warning("timeout reading from %s", peer)
    except Exception:
        log.exception("error handling request from %s", peer)
        _write_response(writer, 500, b"Internal Server Error")
    finally:
        await writer.drain()
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def _serve(cfg: Config) -> None:
    global _config
    _config = cfg

    server = await asyncio.start_server(_handle, "0.0.0.0", cfg.port)
    log.info("Listening on 0.0.0.0:%d", cfg.port)

    loop = asyncio.get_running_loop()
    stop = loop.create_future()

    def _shutdown():
        if not stop.done():
            log.info("Shutting down")
            stop.set_result(None)

    loop.add_signal_handler(signal.SIGTERM, _shutdown)
    loop.add_signal_handler(signal.SIGINT, _shutdown)

    try:
        await stop
    finally:
        server.close()
        await server.wait_closed()
        log.info("Stopped")


def cli_main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="sandbox-comm host daemon")
    parser.add_argument("--port", type=int, default=None, help="TCP port to listen on")
    parser.add_argument("--log-level", default=None)
    parser.add_argument("--sound-file", default=None, help="Audio file to play on 'play' action")
    args = parser.parse_args()

    cfg = load_config()
    if args.port:
        cfg.port = args.port
    if args.log_level:
        cfg.log_level = args.log_level
    if args.sound_file:
        cfg.sound_file = args.sound_file

    logging.basicConfig(
        level=cfg.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        asyncio.run(_serve(cfg))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    cli_main()
