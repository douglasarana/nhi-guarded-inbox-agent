from pathlib import Path

import pytest

from gateway.config import ConfigError, load_classifier_settings, load_service_settings, load_settings

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"


def test_env_overrides_file():
    settings = load_settings(REPO_CONFIG, environ={"MAILBOX": "other@example.com"})
    assert settings.mailbox == "other@example.com"
    assert settings.client_id == "b2fb5490-38d0-455f-8b02-bd67effef61d"


def test_missing_values(tmp_path):
    partial = tmp_path / "config.toml"
    partial.write_text('TENANT_ID = "t"\nCLIENT_ID = "c"\n')
    with pytest.raises(ConfigError) as exc:
        load_settings(partial, environ={})
    assert "KEY_VERSION" in str(exc.value)
    assert "TENANT_ID" not in str(exc.value)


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


def test_service_settings_missing_table(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[server]\nhost = "127.0.0.1"\nport = 8787\n')
    with pytest.raises(ConfigError, match="Missing database config values"):
        load_service_settings(path, environ={})
