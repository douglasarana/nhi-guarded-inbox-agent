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
CLASSIFIER_FIELDS = (
    "provider",
    "model",
    "audience",
    "federation_rule_id",
    "service_account_id",
    "organization_id",
)
FORBIDDEN_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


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


@dataclass(frozen=True)
class ClassifierSettings:
    provider: str
    model: str
    audience: str
    federation_rule_id: str
    service_account_id: str
    organization_id: str


def _read_config(path: str | Path | None, env: Mapping[str, str]) -> dict:
    explicit = path or env.get("GATEWAY_CONFIG")
    config_path = Path(explicit) if explicit else DEFAULT_PATH
    if config_path.is_file():
        with config_path.open("rb") as f:
            return tomllib.load(f)
    if explicit:
        raise ConfigError(f"Config file not found: {config_path}")
    return {}


def load_settings(path: str | Path | None = None, environ: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    data = _read_config(path, env)
    values = {name: str(env.get(name) or data.get(name) or "").strip() for name in FIELDS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(f"Missing config values: {', '.join(missing)}")
    return Settings(**{name.lower(): value for name, value in values.items()})


def refuse_static_credentials(environ: Mapping[str, str] | None = None) -> None:
    env = os.environ if environ is None else environ
    present = [name for name in FORBIDDEN_ENV if name in env]
    if present:
        raise ConfigError(f"Refusing to start with {', '.join(present)} set; unset it to use workload identity")


def load_classifier_settings(
    path: str | Path | None = None, environ: Mapping[str, str] | None = None
) -> ClassifierSettings:
    env = os.environ if environ is None else environ
    refuse_static_credentials(env)
    table = _read_config(path, env).get("classifier") or {}
    values = {name: str(table.get(name) or "").strip() for name in CLASSIFIER_FIELDS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise ConfigError(f"Missing classifier config values: {', '.join(missing)}")
    if values["provider"] != "anthropic":
        raise ConfigError(f"Unsupported classifier provider: {values['provider']}")
    return ClassifierSettings(**values)


SERVICE_TABLES = {
    "server": ("host", "port"),
    "database": ("host", "port", "dbname", "user"),
    "slack": ("channel", "approvers", "escalate_to"),
    "secrets": ("hmac", "monday", "slack", "slack_app", "database"),
}


@dataclass(frozen=True)
class ServiceSettings:
    server: dict
    database: dict
    slack: dict
    secrets: dict


def load_service_settings(path: str | Path | None = None, environ: Mapping[str, str] | None = None) -> ServiceSettings:
    env = os.environ if environ is None else environ
    data = _read_config(path, env)
    tables = {}
    for name, fields in SERVICE_TABLES.items():
        table = data.get(name) or {}
        missing = [field for field in fields if table.get(field) in (None, "")]
        if missing:
            raise ConfigError(f"Missing {name} config values: {', '.join(missing)}")
        tables[name] = {field: table[field] for field in fields}
    return ServiceSettings(**tables)
