"""Client against a local fake of the hub's HTTP API."""

import aiohttp
import pytest
from aiohttp import web
from elero_centero.api import CenteroAuthError, CenteroClient, CenteroError
from test_model import GET_STATES

PASSWORD = "secret-pass"


def make_app(state):
    async def command(request):
        state.setdefault("requests", []).append(dict(request.query))
        if state.get("status"):
            return web.Response(status=state["status"], text="error")
        if request.query.get("XC_PASS") != PASSWORD:
            return web.Response(text='{"XC_ERR":{"code":"000007","msg":"access denied"}}')
        fnc = request.query.get("XC_FNC")
        if fnc == "GetStates":
            return web.Response(text=state.get("states", GET_STATES))
        if fnc in ("SendSC", "doAction"):
            return web.Response(text="{XC_SUC}")
        return web.Response(text='{XC_ERR}{"code":"000002","msg":"unknown function"}')

    app = web.Application()
    app.router.add_get("/command", command)
    return app


@pytest.fixture
async def hub(aiohttp_server):
    state = {}
    server = await aiohttp_server(make_app(state))
    state["host"] = f"{server.host}:{server.port}"
    return state


async def test_reads_shutters(hub):
    client = CenteroClient(hub["host"], "user", PASSWORD)
    try:
        shutters = await client.get_shutters()
    finally:
        await client.close()
    assert sorted(shutters) == ["01", "02", "03", "04"]
    assert hub["requests"][0] == {"XC_FNC": "GetStates", "XC_USER": "user", "XC_PASS": PASSWORD}


@pytest.mark.parametrize(
    ("method", "data"),
    [("open", "0101"), ("close_shutter", "0100"), ("stop", "0102"), ("shadow", "010B")],
)
async def test_commands(hub, method, data):
    client = CenteroClient(hub["host"], "user", PASSWORD)
    try:
        await getattr(client, method)("01")
    finally:
        await client.close()
    assert hub["requests"][-1]["XC_FNC"] == "SendSC"
    assert hub["requests"][-1]["type"] == "ER"
    assert hub["requests"][-1]["data"] == data


async def test_address_is_hex(hub):
    client = CenteroClient(hub["host"], "user", PASSWORD)
    try:
        await client.open("0F")
    finally:
        await client.close()
    assert hub["requests"][-1]["data"] == "0f01"


async def test_run_action(hub):
    client = CenteroClient(hub["host"], "user", PASSWORD)
    try:
        await client.run_action("05")
    finally:
        await client.close()
    assert hub["requests"][-1]["XC_FNC"] == "doAction"
    assert hub["requests"][-1]["ID"] == "05"


async def test_wrong_password(hub):
    client = CenteroClient(hub["host"], "user", "wrong")
    try:
        with pytest.raises(CenteroAuthError):
            await client.get_shutters()
    finally:
        await client.close()


async def test_hub_error_and_http_error(hub):
    client = CenteroClient(hub["host"], "user", PASSWORD)
    try:
        hub["states"] = "<html>busy</html>"
        with pytest.raises(CenteroError):
            await client.get_shutters()
        hub["status"] = 500
        with pytest.raises(CenteroError, match="HTTP 500"):
            await client.get_shutters()
    finally:
        await client.close()


async def test_unreachable_hub_never_shows_the_password(unused_tcp_port):
    client = CenteroClient(f"127.0.0.1:{unused_tcp_port}", "user", PASSWORD)
    try:
        with pytest.raises(CenteroError) as err:
            await client.get_shutters()
    finally:
        await client.close()
    assert PASSWORD not in str(err.value)
    assert err.value.__cause__ is None


async def test_uses_a_given_session(hub):
    async with aiohttp.ClientSession() as session:
        client = CenteroClient(hub["host"], "", PASSWORD, session=session)
        await client.get_shutters()
        await client.close()  # doesn't close a session it didn't create
        assert not session.closed
    assert "XC_USER" not in hub["requests"][0]


class _FailingSession:
    """A session whose request fails with an aiohttp error that carries the full URL, password included."""

    closed = False

    def get(self, url, params=None, **kwargs):
        raise aiohttp.InvalidURL(f"{url}?XC_PASS={params['XC_PASS']}")


async def test_aiohttp_errors_with_the_url_never_show_the_password():
    client = CenteroClient("192.0.2.10", "user", PASSWORD, session=_FailingSession())
    with pytest.raises(CenteroError) as err:
        await client.get_shutters()
    assert PASSWORD not in str(err.value)
    assert err.value.__cause__ is None
    assert err.value.__suppress_context__  # the original error, with the URL, is never shown
