import asyncio
import hashlib
import logging
import os
import re
import sqlite3
from pathlib import Path

import httpx
from qqbot_agent_sdk import MessageToCreate, QQApiClient, QQWebSocket, WSCallbacks

from .servers import Servers

MAX_COMMAND_CHARS = 320
GATEWAY_TIMEOUT_SECONDS = 90


def admin_id(group: str, member: str) -> str:
    # Public identifier only. Grants come exclusively from the operator's allowlist.
    return hashlib.sha256(f"{group}:{member}".encode()).hexdigest()[:20]


async def reply(servers: Servers, admins: set[str], event: dict) -> list[str]:
    text = event.get("content", "").strip()
    if not text.startswith("/") or len(text) > MAX_COMMAND_CHARS:
        return []
    command, *args = text.split()
    group = event["group_openid"]
    if command == "/server":
        return ["用法：/server"] if args else await servers.report(group)
    if command not in ("/addserver", "/delserver"):
        return []
    member = event["author"]["member_openid"]
    if not group or not member:
        return []
    identity = admin_id(group, member)
    if identity not in admins:
        return [f"仅限本群已授权的管理员。\n你的本群授权编号：{identity}"]
    return [await servers.manage(group, command[1:], args)]


async def handle(api: QQApiClient, servers: Servers, admins: set[str], event_type: str, event: dict) -> None:
    if event_type != "GROUP_AT_MESSAGE_CREATE" or not event.get("id") or not event.get("group_openid"):
        return
    try:
        pages = await reply(servers, admins, event)
    except (KeyError, TypeError, AttributeError):
        logging.warning("忽略字段不完整的群事件")
        return
    except sqlite3.Error:
        logging.exception("无法读写服务器列表")
        pages = ["暂时无法读写服务器列表，请稍后再试。"]
    for seq, page in enumerate(pages, start=1):
        message = MessageToCreate(content=page, msg_id=event["id"], msg_seq=seq)
        try:
            await api.post_group_message(event["group_openid"], message)
        except (RuntimeError, httpx.HTTPError):
            logging.error("QQ 群回复失败，请检查消息 URL 配置、平台权限和网络")
            return


async def listen(api: QQApiClient, servers: Servers, admins: set[str]) -> None:
    loop = asyncio.get_running_loop()
    ready = asyncio.Event()
    failed = asyncio.Event()
    session = (None, None)

    def set_session(session_id, seq):
        nonlocal session
        session = (session_id, seq)

    def connected():
        logging.info("已连接 QQ 开放平台")
        loop.call_soon_threadsafe(ready.set)

    def fatal(code, reason):
        logging.error("QQ 网关中断：%s", code)
        loop.call_soon_threadsafe(failed.set)
        loop.call_soon_threadsafe(ready.set)

    gateway = QQWebSocket(WSCallbacks(
        on_message_event=lambda kind, data: handle(api, servers, admins, kind, data),
        on_connected=connected,
        on_disconnected=lambda: logging.warning("QQ 网关断开，等待重连"),
        on_fatal_error=fatal,
        get_token=api.ensure_token_sync,
        clear_token=api.clear_token,
        get_gateway_url=api.get_gateway_url_sync,
        get_session=lambda: session,
        set_session=set_session,
        set_heartbeat_interval=lambda seconds: None,
        fail_pending=lambda reason: None,
    ))
    gateway.start(await api.get_gateway_url(), loop)
    try:
        await asyncio.wait_for(ready.wait(), GATEWAY_TIMEOUT_SECONDS)
        await failed.wait()
    finally:
        await gateway.async_stop()


async def run() -> None:
    app_id, secret = os.environ.get("QQ_APP_ID"), os.environ.get("QQ_APP_SECRET")
    if not app_id or not secret:
        raise SystemExit("请先配置 QQ_APP_ID 和 QQ_APP_SECRET。")
    admins = set(os.environ.get("QQ_ADMINS", "").lower().split())
    if not all(re.fullmatch(r"[0-9a-f]{20}", value) for value in admins):
        raise SystemExit("QQ_ADMINS 应为用空格分隔的本群授权编号。")
    servers = Servers(Path("data/servers.sqlite3"))
    api = QQApiClient(app_id=app_id, client_secret=secret)
    async with httpx.AsyncClient() as client:
        api.setup(client)
        try:
            await listen(api, servers, admins)
        except (TimeoutError, RuntimeError, httpx.HTTPError):
            raise SystemExit("QQ 连接失败，请检查应用凭据、IP 白名单和网关权限。") from None


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("qqbot_agent_sdk").setLevel(logging.WARNING)
    asyncio.run(run())
