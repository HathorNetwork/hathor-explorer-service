from typing import Optional

from common.configuration import DATA_AGGREGATOR_INLINE, HATHOR_NODES
from common.logging import get_logger
from domain.network.node import Node
from gateways.clients.hathor_core_client import HathorCoreAsyncClient
from gateways.node_gateway import NodeGateway
from usecases.aggregate_node_data import AggregateNodeData
from usecases.save_node_data import SaveNodeData

logger = get_logger()


class CollectNodesStatuses:
    """Usecase class to collect nodes statuses"""

    def __init__(self, node_gateway: Optional[NodeGateway] = None) -> None:
        self.node_gateway = node_gateway or NodeGateway()
        self.log = logger.new()

    async def collect(self) -> bool:
        """Collect nodes statuses and send them to data aggregator

        :return: False if the data of any node could not be saved
        :rtype: bool
        """
        saved = True
        self.log.info(f"Collecting status from nodes {HATHOR_NODES}")

        for node in HATHOR_NODES:
            client = HathorCoreAsyncClient(node)
            node_gateway = NodeGateway(hathor_core_async_client=client)
            data = await node_gateway.get_node_status_async()
            saved = self._send(data) and saved

        return saved

    def _send(self, data: dict) -> bool:
        if "error" in data:
            self.log.warning("collect_status_error", error=data["error"])
            return True
        try:
            node = Node.from_status_dict(data)
        except (KeyError, TypeError) as e:
            # An error response without an "error" key (e.g. a 5xx with a JSON body)
            # reaches this point. Skip it, so it doesn't end the collector loop.
            # A full status payload can be large, so log only its start
            self.log.warning(
                "collect_status_error", error=repr(e), data=str(data)[:500]
            )
            return True
        # XXX: https://github.com/HathorNetwork/internal-issues/issues/73
        # A big enough known_peers list can reach the limit of data passed to a lambda.
        # This filters the unnecessary peer ids.
        connected_peer_ids = map(lambda p: p.id, node.connected_peers)
        node.known_peers = [
            peer_id for peer_id in connected_peer_ids if peer_id in node.known_peers
        ]
        if DATA_AGGREGATOR_INLINE:
            return self._aggregate(node)
        self.node_gateway.send_node_to_data_aggregator(node)
        return True

    def _aggregate(self, node: Node) -> bool:
        """Do the work of the data aggregator lambda in this process"""
        try:
            SaveNodeData(self.node_gateway).save(node.to_dict())
            AggregateNodeData(self.node_gateway).aggregate()
        except Exception as e:
            # Redis may be restarting. The next round writes everything again, so
            # don't end the collector loop.
            self.log.error("aggregate_node_error", node=node.id, error=repr(e))
            return False
        return True
