from typing import Callable, Mapping

from anthropic import Anthropic, WorkloadIdentityCredentials, WorkloadIdentityError
from azure.identity import ManagedIdentityCredential

from gateway.config import ClassifierSettings, refuse_static_credentials

RETRY_HINT = "retried once with a new managed identity credential; see the authentication history in the Claude Console"


class EntraIdentityToken:
    def __init__(self, credential, audience: str):
        self._credential = credential
        self._audience = audience

    def __call__(self) -> str:
        return self._credential.get_token(self._audience).token


class FederatedCredentials:
    def __init__(
        self,
        settings: ClassifierSettings,
        credential_factory: Callable[[], object] = ManagedIdentityCredential,
        http_client=None,
    ):
        self._settings = settings
        self._credential_factory = credential_factory
        self._http_client = http_client
        self._credential = None
        self._inner = self._build()

    def __call__(self, *, force_refresh: bool = False):
        try:
            return self._inner(force_refresh=force_refresh)
        except WorkloadIdentityError as exc:
            if exc.status_code != 401:
                raise
        self._release()
        self._inner = self._build()
        try:
            return self._inner(force_refresh=force_refresh)
        except WorkloadIdentityError as exc:
            if exc.status_code != 401:
                raise
            raise WorkloadIdentityError(
                f"{exc.args[0]} ({RETRY_HINT})",
                status_code=exc.status_code,
                body=exc.body,
                request_id=exc.request_id,
            ) from None

    def close(self) -> None:
        self._release()

    def _build(self) -> WorkloadIdentityCredentials:
        self._credential = self._credential_factory()
        return WorkloadIdentityCredentials(
            identity_token_provider=EntraIdentityToken(self._credential, self._settings.audience),
            federation_rule_id=self._settings.federation_rule_id,
            organization_id=self._settings.organization_id,
            service_account_id=self._settings.service_account_id,
            http_client=self._http_client,
        )

    def _release(self) -> None:
        self._inner.close()
        close = getattr(self._credential, "close", None)
        if close:
            close()


def build_client(
    settings: ClassifierSettings,
    credentials: FederatedCredentials | None = None,
    environ: Mapping[str, str] | None = None,
) -> Anthropic:
    refuse_static_credentials(environ)
    return Anthropic(credentials=credentials or FederatedCredentials(settings))
