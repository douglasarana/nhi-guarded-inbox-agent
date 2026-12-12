import msal

from gateway.assertion import Signer, build_client_assertion
from gateway.config import Settings

GRAPH_SCOPE = "https://graph.microsoft.com/.default"


class TokenError(Exception):
    pass


class GraphTokenProvider:
    def __init__(self, settings: Settings, signer: Signer):
        self._app = msal.ConfidentialClientApplication(
            settings.client_id,
            authority=f"https://login.microsoftonline.com/{settings.tenant_id}",
            client_credential={"client_assertion": lambda: build_client_assertion(settings, signer)},
        )

    def get_token(self) -> str:
        result = self._app.acquire_token_for_client(scopes=[GRAPH_SCOPE])
        if not isinstance(result, dict):
            raise TokenError("unknown_error")
        token = result.get("access_token")
        if token:
            return token
        parts = [result.get("error") or "unknown_error", result.get("error_description") or ""]
        raise TokenError(": ".join(part for part in parts if part))
