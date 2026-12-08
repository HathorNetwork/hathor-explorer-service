import asyncio
from unittest.mock import AsyncMock, patch

import pytest

import daemons_runner


class TestDaemonsRunner:
    @patch("daemons_runner.DATA_COLLECTOR_INTERVAL", 42)
    @patch("daemons_runner.DataCollector")
    def test_data_collector_waits_interval_between_rounds(self, data_collector):
        data_collector.return_value.run = AsyncMock()
        # The second wait ends the endless loop
        sleep = AsyncMock(side_effect=[None, asyncio.CancelledError])

        with patch("daemons_runner.asyncio.sleep", sleep):
            with pytest.raises(asyncio.CancelledError):
                asyncio.run(daemons_runner.data_collector())

        assert data_collector.return_value.run.await_count == 2
        assert [call.args for call in sleep.await_args_list] == [(42,), (42,)]
