import unittest
from unittest.mock import MagicMock, patch

from gateways.healthcheck_gateway import HealthcheckGateway


class TestHealthcheckGateway(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.hathor_core_async_client = MagicMock()
        self.cache_client = MagicMock()
        self.elastic_search_client = MagicMock()
        self.wallet_service_db_client = MagicMock()

        self.healthcheck_gateway = HealthcheckGateway(
            hathor_core_async_client=self.hathor_core_async_client,
            cache_client=self.cache_client,
            elastic_search_client=self.elastic_search_client,
            wallet_service_db_client=self.wallet_service_db_client,
        )

    async def test_get_hathor_core_health(self):
        async def mock_get_hathor_core_health(endpoint, **kwargs):
            return {"status": "pass"}

        self.hathor_core_async_client.get.side_effect = mock_get_hathor_core_health
        result = await self.healthcheck_gateway.get_hathor_core_health()
        self.assertEqual(result, {"status": "pass"})
        self.hathor_core_async_client.get.assert_called_once_with(
            "/v1a/health", timeout=5, content_type=None, retry=False
        )

    def test_ping_redis(self):
        self.cache_client.ping.return_value = True
        result = self.healthcheck_gateway.ping_redis()
        self.assertTrue(result)
        self.cache_client.ping.assert_called_once()

    def test_get_elasticsearch_health(self):
        self.elastic_search_client.health.return_value = {"status": "green"}
        result = self.healthcheck_gateway.get_elasticsearch_health()
        self.assertEqual(result, {"status": "green"})
        self.elastic_search_client.health.assert_called_once()

    def test_ping_wallet_service_db(self):
        self.wallet_service_db_client.ping.return_value = (True, "pong")
        result = self.healthcheck_gateway.ping_wallet_service_db()
        self.assertEqual(result, (True, "pong"))
        self.wallet_service_db_client.ping.assert_called_once()

    @patch("gateways.healthcheck_gateway.WalletServiceDBClient")
    @patch("gateways.healthcheck_gateway.ElasticSearchClient")
    def test_optional_clients_are_built_on_first_use(self, elastic, wallet_db):
        gateway = HealthcheckGateway(
            hathor_core_async_client=self.hathor_core_async_client,
            cache_client=self.cache_client,
        )
        gateway.ping_redis()
        elastic.assert_not_called()
        wallet_db.assert_not_called()

        gateway.get_elasticsearch_health()
        gateway.get_elasticsearch_health()
        gateway.ping_wallet_service_db()
        gateway.ping_wallet_service_db()
        elastic.assert_called_once()
        wallet_db.assert_called_once()

    @patch("gateways.clients.elastic_search_client.ELASTIC_CLOUD_ID", None)
    @patch("gateways.clients.elastic_search_client.ELASTIC_NODE", None)
    def test_needs_no_elastic_config_when_its_check_is_off(self):
        gateway = HealthcheckGateway(cache_client=self.cache_client)
        gateway.ping_redis()
        self.cache_client.ping.assert_called_once()
