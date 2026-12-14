from typing import Optional, Tuple

from common.configuration import ELASTIC_INDEX
from gateways.clients.cache_client import CacheClient
from gateways.clients.elastic_search_client import ElasticSearchClient
from gateways.clients.hathor_core_client import HEALTH_ENDPOINT, HathorCoreAsyncClient
from gateways.clients.wallet_service_db_client import WalletServiceDBClient

# The default lambda timeout for the Healtcheck Lambda is set to
# 6 seconds. Therefore, the client should have a lower timeout,
# to let the lambda shut down gracefully.
HEALTHCHECK_CLIENT_TIMEOUT_IN_SECONDS = 5


class HealthcheckGateway:
    def __init__(
        self,
        hathor_core_async_client: Optional[HathorCoreAsyncClient] = None,
        cache_client: Optional[CacheClient] = None,
        elastic_search_client: Optional[ElasticSearchClient] = None,
        wallet_service_db_client: Optional[WalletServiceDBClient] = None,
    ) -> None:
        self.hathor_core_async_client = (
            hathor_core_async_client or HathorCoreAsyncClient()
        )
        self.cache_client = cache_client or CacheClient()
        self._elastic_search_client = elastic_search_client
        self._wallet_service_db_client = wallet_service_db_client

    # These two clients need their own configuration to be built, and their checks are
    # optional. Build them on the first use, so that a disabled check needs no config.
    @property
    def elastic_search_client(self) -> ElasticSearchClient:
        if self._elastic_search_client is None:
            # The index we provide here doesn't make much difference for the healthcheck
            self._elastic_search_client = ElasticSearchClient(ELASTIC_INDEX)
        return self._elastic_search_client

    @property
    def wallet_service_db_client(self) -> WalletServiceDBClient:
        if self._wallet_service_db_client is None:
            self._wallet_service_db_client = WalletServiceDBClient()
        return self._wallet_service_db_client

    async def get_hathor_core_health(self) -> Optional[dict]:
        """Retrieve hathor-core health information"""

        return await self.hathor_core_async_client.get(
            # XXX: We set the expected content_type to None because hathor-core was returning 'text/html' instead of 'application/json'
            # This will be fixed in the next release of hathor-core (v0.63.0)
            # None is better here to avoid having to sync the releases of hathor-core and explorer-service
            HEALTH_ENDPOINT,
            timeout=HEALTHCHECK_CLIENT_TIMEOUT_IN_SECONDS,
            content_type=None,
            # The health endpoint returns 503 when the fullnode is unhealthy, which
            # is a legitimate answer (the body still carries the 'status') rather than
            # a transient gateway error. Retrying it would only waste the tight
            # healthcheck timeout budget, so we opt out of retries here.
            retry=False,
        )

    def ping_redis(self) -> bool:
        """Ping redis to check if it's alive"""

        return self.cache_client.ping()

    def get_elasticsearch_health(self) -> dict:
        """Retrieve elasticsearch health information"""

        return self.elastic_search_client.health()

    def ping_wallet_service_db(self) -> Tuple[bool, dict]:
        """Ping the database to check if it's alive"""

        return self.wallet_service_db_client.ping()
