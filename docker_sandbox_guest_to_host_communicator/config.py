import os
import dataclasses
from pathlib import Path
from typing import List
from urllib.parse import urlparse

try:
    import tomllib
except ImportError:
    try:
        import tomli as tomllib  # type: ignore
    except ImportError:
        tomllib = None  # type: ignore

DEFAULT_HOST = "host.docker.internal"
DEFAULT_PORT = 9999
_CONFIG_PATHS = [
    Path.home() / ".config" / "sandbox-comm" / "config.toml",
    Path("/etc/sandbox-comm/config.toml"),
]


@dataclasses.dataclass
class Config:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    allowed_commands: List[str] = dataclasses.field(default_factory=list)
    log_level: str = "INFO"
    sound_file: str = ""


def load_config() -> Config:
    cfg = Config()

    for path in _CONFIG_PATHS:
        if path.exists():
            if tomllib is None:
                raise RuntimeError(
                    f"Config file found at {path} but no TOML parser available. "
                    "Install tomli (pip install tomli) for Python < 3.11, "
                    "or upgrade to Python 3.11+."
                )
            with open(path, "rb") as f:
                data = tomllib.load(f)
            cfg.host = data.get("host", cfg.host)
            cfg.port = int(data.get("port", cfg.port))
            cfg.log_level = data.get("log_level", cfg.log_level)
            cfg.allowed_commands = data.get("allowed_commands", cfg.allowed_commands)
            cfg.sound_file = data.get("sound_file", cfg.sound_file)
            break

    # SANDBOX_COMM_URL overrides host and port (e.g. "http://host.docker.internal:9999")
    if "SANDBOX_COMM_URL" in os.environ:
        parsed = urlparse(os.environ["SANDBOX_COMM_URL"])
        if parsed.hostname:
            cfg.host = parsed.hostname
        if parsed.port:
            cfg.port = parsed.port

    return cfg
