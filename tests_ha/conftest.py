"""Home Assistant tests with an in-memory fake of the hub."""

import time
from unittest.mock import patch

import pytest

from custom_components.elero_centero.api import CenteroAuthError, CenteroError
from custom_components.elero_centero.model import Shutter

pytest_plugins = "pytest_homeassistant_custom_component"

HOST = "192.0.2.10"
PASSWORD = "secret-pass"


class FakeHub:
    def __init__(self):
        now = int(time.time())
        self.states = {"01": 0x01, "02": 0x01, "03": 0x02, "04": 0x01}
        self.updated = dict.fromkeys(self.states, now)
        self.password = PASSWORD
        self.down = False  # the hub can't be reached
        self.commands: list[tuple[str, str]] = []
        self.reads = 0
        self.hold_reads = None  # an asyncio.Event: reads take their snapshot, then wait for it

    def set(self, address, status):
        self.states[address] = status
        self.updated[address] = int(time.time())

    def install(self):
        hub = self

        class FakeClient:
            def __init__(self, host, username, password, session=None):
                self.host = host
                self.password = password

            def _check(self):
                if hub.down:
                    raise CenteroError("GetStates: can't reach the hub (ClientConnectorError)")
                if self.password != hub.password:
                    raise CenteroAuthError("GetStates: the hub refused the user name or password")

            async def close(self):
                pass

            async def get_shutters(self):
                self._check()
                hub.reads += 1
                snapshot = {
                    a: Shutter(address=a, sid=f"{i:02X}", status=s, updated=hub.updated[a])
                    for i, (a, s) in enumerate(sorted(hub.states.items()), start=1)
                }
                if hub.hold_reads is not None:
                    await hub.hold_reads.wait()
                return snapshot

            async def open(self, address):
                self._check()
                hub.commands.append(("open", address))
                hub.set(address, 0x0A)

            async def close_shutter(self, address):
                self._check()
                hub.commands.append(("close", address))
                hub.set(address, 0x0B)

            async def stop(self, address):
                self._check()
                hub.commands.append(("stop", address))
                hub.set(address, 0x0D)

            async def shadow(self, address):
                self._check()
                hub.commands.append(("shadow", address))
                # from the bottom the shutter moves up to its shadow position, otherwise down
                hub.set(address, 0x0A if hub.states[address] == 0x02 else 0x0B)

            async def run_action(self, action_id):
                self._check()
                hub.commands.append(("action", action_id))

        return [
            patch("custom_components.elero_centero.CenteroClient", FakeClient),
            patch("custom_components.elero_centero.config_flow.CenteroClient", FakeClient),
        ]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def hub():
    fake = FakeHub()
    patches = fake.install()
    for p in patches:
        p.start()
    yield fake
    for p in patches:
        p.stop()
