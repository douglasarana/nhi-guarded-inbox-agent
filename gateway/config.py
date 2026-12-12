import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

DEFAULT_PATH = Path("/opt/dial-agent/config.toml")
FIELDS = (
    "TENANT_ID",
    "CLIENT_ID",
    "KEY_VAULT_URL",
    "KEY_NAME",
    "KEY_VERSION",
    "CERT_THUMBPRINT",
    "MAILBOX",
)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    tenant_id: str
    client_id: str
    key_vault_url: str
    key_name: str
    key_version: str
    cert_thumbprint: str
    mailbox: str

    @property
    def key_id(self) -> str:
        return f"{self.key_vault_url.rstrip('/')}/keys/{self.key_name}/{self.key_version}"


def load_settings(path: str | Path | None = None, environ: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    explicit = path or env.get("GATEWAY_CONFIG")
    config_path = Path(explicit) if explicit else DEFAULT_PATH
    data: dict = {}
    if config_path.is_file():
        with config_path.open("rb") as f:
            data = tomllib.load(f)
    elif explicit:
        raise ConfigError(f"Config file not found: {config_path}")
    values = {name: str(env.get(name) or data.get(name) or "").strip() for name in FIELDS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(f"Missing config values: {', '.join(missing)}")
    return Settings(**{name.lower(): value for name, value in values.items()})
