from azure.keyvault.secrets import SecretClient

from gateway.config import ConfigError


def load_secrets(vault_url: str, credential, names: dict[str, str], client_factory=SecretClient) -> dict[str, str]:
    values = {}
    with client_factory(vault_url, credential) as client:
        for key, name in names.items():
            value = client.get_secret(name).value
            if not value:
                raise ConfigError(f"Key Vault secret is empty: {name}")
            values[key] = value
    return values
