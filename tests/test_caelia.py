import asyncio
import json
import tempfile
import unittest
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image
from qqbot_agent_sdk import QQApiClient

from caelia.main import handle, reply
from caelia.minecraft import Status, query
from caelia.roles import admin_id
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
        await self.send("/addserver 测试服 2 mc.example.com:25000", "admin")
        self.servers = Servers(self.path)
        self.assertIn("还没有服务器", (await self.send("/ping", group="two"))[0])
        with patch("caelia.servers.query", return_value=Status(23, 2, 20, ("Alex", "Steve"))) as ping:
            page, = await self.send("/ping")
            ping.assert_awaited_once_with("mc.example.com", 25000)
            for field in ("测试服 2", "mc.example.com:25000", "23 ms", "2/20", "Alex", "Steve"):
                self.assertIn(field, page.text)
        await self.send("/delserver 测试服 2", "admin")
        self.assertIn("还没有服务器", (await self.send("/ping"))[0])

    async def test_op_shares_existing_server_and_unshares_without_deleting_it(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        await self.send("/addserver 测试服 2 mc.example.com", "admin")
        self.assertIn("还没有服务器", (await self.send("/ping", group="two"))[0])
        await self.send("/shareserver 测试服 2", "first")
        with patch("caelia.servers.query", return_value=Status(23, 1, 20, ("Alex",))):
            page, = await self.send("/ping", group="two")
            self.assertIn("【共享】测试服 2", page.text)
            self.servers = Servers(self.path)
            page, = await self.send("/server", group="new")
            self.assertIn("mc.example.com", page.text)
            await self.send("/unshareserver 测试服 2", "first")
            self.assertIn("还没有服务器", (await self.send("/ping", group="new"))[0])
        self.assertEqual(self.servers.list_servers("one"), [("测试服 2", "mc.example.com")])

    async def test_admin_cannot_publish_or_remove_shared_server(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        await self.send("/addserver A mc.example.com", "admin")
        self.assertIn("仅 OP", (await self.send("/shareserver A", "admin"))[0])
        self.assertEqual(self.servers.list_servers("two"), [])
        await self.send("/shareserver A", "first")
        self.assertIn("仅 OP", (await self.send("/unshareserver A", "admin"))[0])
        self.assertIn("/unshareserver", (await self.send("/delserver A", "admin"))[0])
        self.assertEqual(self.servers.list_servers("two"), [("【共享】A", "mc.example.com")])

    async def test_sharing_uses_only_local_records_and_preserves_name_collisions(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        await self.send(f"/addop 10001 {admin_id('two', 'other')}", "first")
        await self.send("/addserver A mc.example.com", "admin")
        self.assertIn("本群没有", (await self.send("/shareserver A", "other", "two"))[0])
        await self.send("/shareserver A", "first")
        await self.send("/addserver A local.example.com", "other", "two")
        self.assertIn("未覆盖", (await self.send("/shareserver A", "other", "two"))[0])
        self.assertEqual(self.servers.list_servers("two"), [
            ("【共享】A", "mc.example.com"), ("A", "local.example.com"),
        ])
        await self.send("/unshareserver A", "other", "two")
        self.assertEqual(self.servers.list_servers("two"), [("A", "local.example.com")])

    async def test_name_without_address_does_not_save_numeric_suffix(self):
        hint, = await self.send("/addserver 测试服 2", "admin")
        self.assertIn("地址", hint)
        self.assertEqual(self.servers.list_servers("one"), [])

    async def test_member_checks_unsaved_server_without_changing_list(self):
        with patch("caelia.servers.query", return_value=Status(5, 1, 64, ("Alex",))) as ping:
            page, = await self.send("/pingip mc.example.com:25566")
            ping.assert_awaited_once_with("mc.example.com", 25566)
            for field in ("mc.example.com:25566", "5 ms", "1/64", "Alex"):
                self.assertIn(field, page.text)
        self.assertEqual(self.servers.list_servers("one"), [])

    async def test_single_server_limit_is_per_member(self):
        with patch("caelia.servers.query", return_value=Status(5, 0, 10, ())) as ping:
            await self.send("/pingip mc.example.com")
            self.assertIn("再试", (await self.send("/pingip other.example.com"))[0])
            await self.send("/pingip other.example.com", "second")
            self.assertEqual(ping.await_count, 2)

    async def test_grant_is_scoped_to_member_and_group(self):
        await self.send("/addserver A mc.example.com", "admin")
        fake = message("/delserver A")
        fake["author"]["role"] = "owner"
        denial, = await reply(self.servers, self.admins, fake)
        self.assertIn(admin_id("one", "member"), denial)
        await self.send("/addserver B mc.example.com", "admin", "two")
        self.assertEqual(self.servers.list_servers("one"), [("A", "mc.example.com")])
        self.assertEqual(self.servers.list_servers("two"), [])

    async def test_only_ops_can_grant_and_revoke_across_bound_groups(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        target = admin_id("two", "member")
        self.assertIn("仅 OP", (await self.send(f"/addop 10002 {target}", "admin"))[0])
        self.assertIn("首次授权", (await self.send("/addadmin 10002", "first"))[0])
        await self.send(f"/addadmin 10002 {target}", "first")
        await self.send(f"/addadmin 10002 {admin_id('one', 'member')}", "first")
        self.servers = Servers(self.path)
        self.assertIn("已添加", (await self.send("/addserver A mc.example.com", group="two"))[0])
        self.assertIn("仅 OP", (await self.send("/addop 10002"))[0])
        await self.send("/deladmin 10002", "first")
        self.assertIn("仅限", (await self.send("/delserver A", group="two"))[0])
        self.assertIn("仅限", (await self.send("/addserver B mc.example.com"))[0])
        await self.send("/addop 10002", "first")
        self.assertIn("已删除", (await self.send("/delserver A", group="two"))[0])
        await self.send("/delop 10002", "first")
        self.assertIn("仅 OP", (await self.send("/addadmin 10002"))[0])
        self.assertIn("最后一位", (await self.send("/delop 10001", "first"))[0])

    async def test_op_looks_up_only_the_number_bound_in_this_group(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        other = admin_id("two", "member")
        await self.send("/id", group="two")
        await self.send(f"/addadmin 10002 {other}", "first")
        self.assertIn("本群暂无", (await self.send("/id 10002", "first"))[0])
        own, = await self.send("/id")
        local = admin_id("one", "member")
        self.assertIn(local, own)
        await self.send(f"/addadmin 10002 {local}", "first")
        self.servers = Servers(self.path)
        result, = await self.send("/id 10002", "first")
        self.assertIn(local, result)
        self.assertNotIn(other, result)
        self.assertIn("用法", (await self.send("/id 10002 10003", "first"))[0])

    async def test_id_lookup_requires_op_even_for_admins(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        await self.send("/id", "first")
        await self.send(f"/addadmin 10002 {admin_id('one', 'second')}", "first")
        for member in ("member", "second"):
            denial, = await self.send("/id 10001", member)
            self.assertIn("仅 OP", denial)
            self.assertNotIn(admin_id("one", "first"), denial)

    async def test_lookup_returns_local_id_not_union_id_for_a_known_user(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        await self.send(f"/addadmin 10002 {admin_id('two', 'member')}", "first")
        for group in ("two", "one"):
            event = message("/id", group=group)
            event["author"]["union_openid"] = "shared"
            await reply(self.servers, self.admins, event)
        result, = await self.send("/id 10002", "first")
        self.assertIn(admin_id("one", "member"), result)
        self.assertNotIn(admin_id("union", "shared"), result)

    async def test_union_only_links_the_same_platform_identity(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        for group, member in (("one", "first"), ("two", "other")):
            event = message("/id", member, group)
            event["author"]["union_openid"] = "same-user"
            self.assertIn("OP", (await reply(self.servers, set(), event))[0])
        event["author"]["union_openid"] = "someone-else"
        self.assertNotIn("OP", (await reply(self.servers, set(), event))[0])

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
        self.assertIn("A · 暂无响应", page.text)
        self.assertIn("B · 3/10", page.text)
        self.assertIn("未公开", page.text)

    async def test_internal_dns_address_is_not_contacted(self):
        with patch.object(asyncio.get_running_loop(), "getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 25565))]), \
             patch("asyncio.open_connection") as connect:
            with self.assertRaises(ValueError):
                await query("mc.example.com", 25565)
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
                status = await query("mc.example.com", 25565)
        self.assertIn(b"mc.example.com", requests[0])
        self.assertEqual((status.online, status.maximum, status.players), (2, 20, ("Alex",)))

    async def test_status_panel_is_uploaded_then_sent_as_a_group_reply(self):
        requests = []

        def receive(request):
            requests.append((request.url.path, json.loads(request.content)))
            return httpx.Response(200, json={"file_info": "image-token"})

        api = QQApiClient("123", "test-secret")
        async with httpx.AsyncClient(transport=httpx.MockTransport(receive)) as client:
            api.setup(client)
            with patch.object(api, "ensure_token", return_value="test-token"), \
                 patch("caelia.servers.query", return_value=Status(3, 1, 64, ("Alex",))):
                await handle(api, self.servers, self.admins, "GROUP_AT_MESSAGE_CREATE", message("/pingip mc.example.com"))
        (path, upload), sent = requests
        self.assertEqual(path, "/v2/groups/one/files")
        with Image.open(BytesIO(b64decode(upload.pop("file_data"))), formats=["PNG"]) as image:
            image.verify()
        self.assertEqual(upload, {"file_type": 1, "srv_send_msg": False})
        self.assertEqual(sent, ("/v2/groups/one/messages", {
            "content": "\n", "msg_type": 7, "media": {"file_info": "image-token"},
            "msg_id": "message-id", "msg_seq": 1,
        }))

    async def test_upload_failure_reuses_query_for_text_reply(self):
        await self.send("/addserver 生存服 mc.example.com", "admin")
        api = QQApiClient("123", "test-secret")
        with patch("caelia.servers.query", return_value=Status(3, 2, 64, ("Alex",))) as ping, \
             patch.object(api, "upload_group_file", side_effect=RuntimeError()), \
             patch.object(api, "post_group_message") as post, self.assertLogs(level="WARNING"):
            await handle(api, self.servers, self.admins, "GROUP_AT_MESSAGE_CREATE", message("/ping"))
        ping.assert_awaited_once()
        post.assert_awaited_once()
        self.assertEqual(post.await_args.args[1].content, "\n🟢 生存服 · 2/64 人 · 3 ms\nmc.example.com\n玩家 ID：Alex（仅显示 1 人）")

    async def test_full_group_keeps_all_players_within_qq_reply_limit(self):
        for index in range(8):
            await self.send(f"/addserver 测试服 {index} mc.example.com", "admin")
        players = tuple(f"Player{index:010}" for index in range(64))
        with patch("caelia.servers.query", return_value=Status(3, 64, 64, players)):
            pages = await self.send("/ping")
        self.assertLessEqual(len(pages), 5)
        self.assertTrue(all(len(f"\n{page.text}") <= 3000 for page in pages))
        self.assertEqual([card.name for page in pages for card in page.cards], [f"测试服 {i}" for i in range(8)])
        self.assertEqual(sum(page.text.count(players[-1]) for page in pages), 8)

    async def test_full_shared_and_group_lists_fit_qq_reply_limit(self):
        self.servers.roles.bootstrap("10001", admin_id("one", "first"))
        await self.send(f"/addop 10001 {admin_id('two', 'other')}", "first")
        for index in range(8):
            await self.send(f"/addserver S{index} shared.example.com", "first")
            await self.send(f"/shareserver S{index}", "first")
            await self.send(f"/addserver L{index} local.example.com", "other", "two")
        self.assertEqual(len(self.servers.list_servers("one")), 8)
        self.assertIn("最多共享", (await self.send("/shareserver L0", "other", "two"))[0])
        players = tuple(f"Player{index:010}" for index in range(64))
        with patch("caelia.servers.query", return_value=Status(3, 64, 64, players)):
            pages = await self.send("/ping", group="two")
        self.assertLessEqual(len(pages), 5)
        self.assertTrue(all(len(f"\n{page.text}") <= 3000 for page in pages))
        self.assertEqual(sum(len(page.cards) for page in pages), 16)
        for page in pages:
            for card in page.cards:
                self.assertEqual(card.status.players, players)
                self.assertIn(card.name, page.text)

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
                    await handle(api, self.servers, self.admins, kind, message("/ping"))
        self.assertEqual(requests, [
            {"content": "\nfirst", "msg_type": 0, "msg_id": "message-id", "msg_seq": 1},
            {"content": "\nsecond", "msg_type": 0, "msg_id": "message-id", "msg_seq": 2},
        ])
