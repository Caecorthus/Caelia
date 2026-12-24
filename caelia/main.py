import asyncio
import logging
import os
import re
import sqlite3
from base64 import b64encode
from pathlib import Path

import httpx
from qqbot_agent_sdk import (
    MEDIA_TYPE_IMAGE, MediaInfo, MessageToCreate, QQApiClient, QQMessageType, QQWebSocket, WSCallbacks,
)
from qqbot_agent_sdk.dto import RichMediaMessage

from .panel import Panel
from .roles import ROLE_COMMANDS, SHARE_COMMANDS
from .servers import Servers

MANAGEMENT_COMMANDS = {"/addserver", "/delserver", "/id", *ROLE_COMMANDS, *SHARE_COMMANDS}
MAX_COMMAND_CHARS = 320
GATEWAY_TIMEOUT_SECONDS = 90


async def reply(servers: Servers, admins: set[str], event: dict) -> list[str | Panel]:
    text = event.get("content", "").strip()
    if not text.startswith("/") or len(text) > MAX_COMMAND_CHARS:
        return []
    command, *args = text.split()
    group = event["group_openid"]
    if command in ("/ping", "/server"):
        return ["用法：/ping"] if args else await servers.report(group)
    if command == "/pingip":
        if len(args) != 1:
            return ["用法：/pingip <IP或域名[:端口]>"]
        return [await servers.check_ip(group, event["author"]["member_openid"], args[0])]
    if command not in MANAGEMENT_COMMANDS:
        return []
    author = event["author"]
    member = author["member_openid"]
    if not group or not member:
        return []
    response = await asyncio.to_thread(
        servers.roles.authorize, group, member, author.get("union_openid"), command, args, admins
    )
    if response is not None:
        return [response]
    return [await servers.manage(group, command, args)]


async def send_panel(api: QQApiClient, group: str, msg_id: str, seq: int, panel: Panel) -> None:
    data = await asyncio.to_thread(lambda: b64encode(panel.png).decode("ascii"))
    upload = RichMediaMessage(file_type=MEDIA_TYPE_IMAGE, file_data=data, srv_send_msg=False)
    result = await api.upload_group_file(group, upload)
    token = result.get("file_info")
    if not isinstance(token, str) or not token:
        raise RuntimeError("QQ 未返回图片凭据")
    message = MessageToCreate(
        content="\n", msg_type=QQMessageType.RICH_MEDIA, media=MediaInfo(file_info=token),
        msg_id=msg_id, msg_seq=seq,
    )
    await api.post_group_message(group, message)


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
    group = event["group_openid"]
    for seq, page in enumerate(pages, start=1):
        if isinstance(page, Panel):
            try:
                await send_panel(api, group, event["id"], seq, page)
                continue
            except (OSError, ValueError, RuntimeError, httpx.HTTPError):
                logging.warning("状态图生成或发送失败，改用文字回复")
                page = page.text
        message = MessageToCreate(content=f"\n{page}", msg_id=event["id"], msg_seq=seq)
        try:
            await api.post_group_message(group, message)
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
