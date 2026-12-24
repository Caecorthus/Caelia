import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from qqbot_agent_sdk import QQApiClient

from caelia.main import admin_id, handle, reply
from caelia.minecraft import Status, query
from caelia.servers import Servers


def message(text, member="member", group="one"):
    return {
        "id": "message-id", "group_openid": group,
        "author": {"member_openid": member}, "content": f" {text}",
    }


class CaeliaTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "servers.sqlite3"
        self.servers = Servers(self.path)
        self.admins = {admin_id("one", "admin")}

    async def send(self, text, member="member", group="one"):
        return await reply(self.servers, self.admins, message(text, member, group))

    async def test_authorized_admin_manages_persistent_group_list(self):
        await self.send("/addserver 生存 mc.example.com:25000", "admin")
        self.servers = Servers(self.path)
        self.assertIn("还没有服务器", (await self.send("/server", group="two"))[0])
        with patch("caelia.servers.query", return_value=Status(23, 2, 20, ("Alex", "Steve"))) as ping:
            page, = await self.send("/server")
            ping.assert_awaited_once_with("mc.example.com:25000")
            for field in ("生存", "mc.example.com:25000", "23 ms", "2/20", "Alex", "Steve"):
                self.assertIn(field, page)
        await self.send("/delserver 生存", "admin")
        self.assertIn("还没有服务器", (await self.send("/server"))[0])

    async def test_grant_is_scoped_to_member_and_group(self):
        await self.send("/addserver A mc.example.com", "admin")
        fake = message("/delserver A")
        fake["author"]["role"] = "owner"
        denial, = await reply(self.servers, self.admins, fake)
        self.assertIn(admin_id("one", "member"), denial)
        await self.send("/addserver B mc.example.com", "admin", "two")
        self.assertEqual(self.servers.list_servers("one"), [("A", "mc.example.com")])
        self.assertEqual(self.servers.list_servers("two"), [])

    async def test_duplicate_does_not_overwrite(self):
        await self.send("/addserver A mc.example.com", "admin")
        result, = await self.send("/addserver A other.example.com", "admin")
        self.assertIn("已存在", result)
        self.assertEqual(self.servers.list_servers("one"), [("A", "mc.example.com")])

    async def test_offline_and_hidden_players_are_distinct(self):
        for name in ("A", "B"):
            await self.send(f"/addserver {name} mc.example.com", "admin")
        with patch("caelia.servers.query", side_effect=[TimeoutError(), Status(15, 3, 10, ())]):
            page, = await self.send("/server")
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

    async def test_official_group_reply_uses_original_id_and_unique_sequences(self):
        requests = []

        def receive(request):
            self.assertEqual(request.url.path, "/v2/groups/one/messages")
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={"id": "reply-id"})

        api = QQApiClient("123", "test-secret")
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            api.setup(client)
            with patch.object(api, "ensure_token", return_value="test-token"), \
                 patch.object(self.servers, "report", return_value=["first", "second"]):
                for kind in ("C2C_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE"):
                    await handle(api, self.servers, self.admins, kind, message("/server"))
        self.assertEqual(requests, [
            {"content": "first", "msg_type": 0, "msg_id": "message-id", "msg_seq": 1},
            {"content": "second", "msg_type": 0, "msg_id": "message-id", "msg_seq": 2},
        ])
