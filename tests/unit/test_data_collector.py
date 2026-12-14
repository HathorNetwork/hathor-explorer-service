from unittest.mock import AsyncMock, patch

import pytest

from daemons.data_collector import DataCollector


@pytest.mark.parametrize("saved", [True, False])
async def test_pings_only_when_the_data_was_saved(saved):
    ping_manager = AsyncMock()
    with patch("daemons.data_collector.CollectNodesStatuses") as collect:
        collect.return_value.collect = AsyncMock(return_value=saved)
        await DataCollector(ping_manager).run()

    assert ping_manager.send_ping.await_count == int(saved)
