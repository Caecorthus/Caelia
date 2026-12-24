import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from websockets.asyncio.server import serve

from caelia.main import reply, run
from caelia.minecraft import Status, query
from caelia.servers import Servers


def message(text, role="member", group=1):
    return {
        "post_type": "message", "message_type": "group", "group_id": group,
        "self_id": 10, "user_id": 11, "sender": {"role": role},
        "message": [{"type": "text", "data": {"text": text}}],
    }


class CaeliaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "servers.sqlite3"
        self.servers = Servers(self.path)

    async def test_group_admin_and_owner_manage_persistent_group_list(self):
        await reply(self.servers, message("/addserver 生存 mc.example.com:25000", "admin"))
        servers = Servers(self.path)
        self.assertIn("还没有服务器", (await reply(servers, message("/server", group=2)))[0])
        with patch("caelia.servers.query", return_value=Status(23, 2, 20, ("Alex", "Steve"))) as ping:
            page, = await reply(servers, message("/server"))
            ping.assert_awaited_once_with("mc.example.com:25000")
            for field in ("生存", "mc.example.com:25000", "23 ms", "2/20", "Alex", "Steve"):
                self.assertIn(field, page)
        await reply(servers, message("/delserver 生存", "owner"))
        self.assertIn("还没有服务器", (await reply(servers, message("/server")))[0])

    async def test_member_cannot_change_list(self):
        await reply(self.servers, message("/addserver A mc.example.com", "owner"))
        await reply(self.servers, message("/delserver A"))
        await reply(self.servers, message("/addserver B mc.example.com"))
        self.assertEqual(self.servers.list_servers("1"), [("A", "mc.example.com")])

    async def test_duplicate_does_not_overwrite(self):
        await reply(self.servers, message("/addserver A mc.example.com", "admin"))
        result, = await reply(self.servers, message("/addserver A other.example.com", "admin"))
        self.assertIn("已存在", result)
        self.assertEqual(self.servers.list_servers("1"), [("A", "mc.example.com")])

    async def test_offline_and_hidden_players_are_distinct(self):
        for name in ("A", "B"):
            await reply(self.servers, message(f"/addserver {name} mc.example.com", "admin"))
        with patch("caelia.servers.query", side_effect=[TimeoutError(), Status(15, 3, 10, ())]):
            page, = await reply(self.servers, message("/server"))
        self.assertIn("A · 暂无响应", page)
        self.assertIn("B · 3/10", page)
        self.assertIn("未公开", page)

    async def test_internal_dns_address_is_not_contacted(self):
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 25565))]), \
             patch("asyncio.open_connection") as connect:
            with self.assertRaises(ValueError):
                await query("mc.example.com:25565")
            connect.assert_not_called()

    async def test_java_status_preserves_hostname_and_filters_fake_sample_entries(self):
        payload = b'{"players":{"online":2,"max":20,"sample":[{"name":"Alex"},{"name":"[CQ:at,qq=all]"}]}}'
        requests = []

        async def respond(reader, writer):
            size = (await reader.readexactly(1))[0]
            requests.append(await reader.readexactly(size + 2))
            writer.write(bytes([len(payload) + 2, 0, len(payload)]) + payload)
            await writer.drain()
            writer.close()

        async with await asyncio.start_server(respond, "127.0.0.1", 0) as server:
            with patch("caelia.minecraft.endpoint", return_value=server.sockets[0].getsockname()):
                status = await query("mc.example.com:25565")
        self.assertIn(b"mc.example.com", requests[0])
        self.assertEqual((status.online, status.maximum, status.players), (2, 20, ("Alex",)))

    async def test_onebot_reconnects_and_replies_to_the_originating_group(self):
        received = asyncio.Queue()
        connections = []

        async def onebot(socket):
            connections.append(socket.request.headers["Authorization"])
            if len(connections) == 1:
                return
            await socket.send(json.dumps(message("/server", group=42)))
            await received.put(json.loads(await socket.recv()))
            await socket.wait_closed()

        async with serve(onebot, "127.0.0.1", 0) as server:
            url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
            with patch("caelia.main.RECONNECT_SECONDS", 0):
                bot = asyncio.create_task(run(self.servers, url, "test"))
                try:
                    result = await asyncio.wait_for(received.get(), 3)
                finally:
                    bot.cancel()
                    await asyncio.gather(bot, return_exceptions=True)
        self.assertEqual(connections, ["Bearer test", "Bearer test"])
        self.assertEqual(result["action"], "send_group_msg")
        self.assertEqual(result["params"]["group_id"], 42)
        self.assertEqual(result["params"]["message"][0]["type"], "text")
