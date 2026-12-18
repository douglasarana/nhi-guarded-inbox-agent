from pathlib import Path

import pytest

from gateway.config import FIELDS, ConfigError, load_classifier_settings, load_service_settings, load_settings

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def test_loads_repo_config():
    settings = load_settings(REPO_CONFIG, environ={})
    assert settings.tenant_id == "726b0d21-235a-401b-99ad-3184c04386e7"
    assert settings.mailbox == "quotes@dialcleaning.onmicrosoft.com"
    assert settings.key_id == (
        "https://kv-dial-nhi-2612.vault.azure.net/keys/nhi-dial-inbox-agent/02d6b77d274544f6ba75911f4d9f813c"
    )


def test_env_overrides_file():
    settings = load_settings(REPO_CONFIG, environ={"MAILBOX": "other@example.com"})
    assert settings.mailbox == "other@example.com"
    assert settings.client_id == "b2fb5490-38d0-455f-8b02-bd67effef61d"


def test_path_from_gateway_config_env():
    settings = load_settings(environ={"GATEWAY_CONFIG": str(REPO_CONFIG)})
    assert settings.key_name == "nhi-dial-inbox-agent"


def test_env_only(tmp_path, monkeypatch):
    monkeypatch.setattr("gateway.config.DEFAULT_PATH", tmp_path / "absent.toml")
    env = {name: f"value-{name}" for name in FIELDS}
    settings = load_settings(environ=env)
    assert settings.tenant_id == "value-TENANT_ID"


def test_missing_values(tmp_path):
    partial = tmp_path / "config.toml"
    partial.write_text('TENANT_ID = "t"\nCLIENT_ID = "c"\n')
    with pytest.raises(ConfigError) as exc:
        load_settings(partial, environ={})
    assert "KEY_VERSION" in str(exc.value)
    assert "TENANT_ID" not in str(exc.value)


def test_explicit_path_not_found(tmp_path):
    with pytest.raises(ConfigError):
        load_settings(tmp_path / "absent.toml", environ={})


def test_loads_classifier_config():
    settings = load_classifier_settings(REPO_CONFIG, environ={})
    assert settings.provider == "anthropic"
    assert settings.model == "claude-haiku-5-5"
    assert settings.audience == "api://c2a49c03-826e-475e-bc2e-b5f084587874/.default"
    assert settings.federation_rule_id == "fdrl_01KohkFKKgQj4ytqj9gwDedh"
    assert settings.service_account_id == "svac_01XKACUKdFSAmfUsQxX2cZew"
    assert settings.organization_id == "451a281d-d728-8050-8000-076ea54c7576"


@pytest.mark.parametrize("name", ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"])
@pytest.mark.parametrize("value", ["sk-ant-test", ""])
def test_classifier_refuses_static_credentials(name, value):
    with pytest.raises(ConfigError) as exc:
        load_classifier_settings(REPO_CONFIG, environ={name: value})
    assert name in str(exc.value)
    assert "sk-ant-test" not in str(exc.value)


def test_classifier_missing_table(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('TENANT_ID = "t"\n')
    with pytest.raises(ConfigError) as exc:
        load_classifier_settings(config, environ={})
    assert "federation_rule_id" in str(exc.value)


def test_classifier_unknown_provider(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text(REPO_CONFIG.read_text().replace('provider = "anthropic"', 'provider = "other"'))
    with pytest.raises(ConfigError) as exc:
        load_classifier_settings(config, environ={})
    assert "other" in str(exc.value)


def test_loads_repo_service_settings():
    settings = load_service_settings(REPO_CONFIG, environ={})
    assert settings.server == {"host": "172.17.0.1", "port": 8787}
    assert settings.database["user"] == "dial_gateway"
    assert "password" not in settings.database
    assert set(settings.secrets) == {"hmac", "monday", "discord", "database"}


def test_service_settings_missing_table(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[server]\nhost = "127.0.0.1"\nport = 8787\n')
    with pytest.raises(ConfigError, match="Missing database config values"):
        load_service_settings(path, environ={})
