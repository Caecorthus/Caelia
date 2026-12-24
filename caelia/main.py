import asyncio
import json
import logging
import os
import sqlite3
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .servers import Servers

RECONNECT_SECONDS = 5
MAX_COMMAND_CHARS = 320


def command_text(event: dict) -> str:
    if event.get("post_type") != "message" or event.get("message_type") != "group":
        return ""
    if not event.get("group_id") or event.get("user_id") == event.get("self_id"):
        return ""
    segments = event["message"]
    if segments and segments[0]["type"] == "at" and str(segments[0]["data"]["qq"]) == str(event["self_id"]):
        segments = segments[1:]
    if any(segment["type"] != "text" for segment in segments):
        return ""
    return "".join(segment["data"]["text"] for segment in segments).strip()


async def reply(servers: Servers, event: dict) -> list[str]:
    text = command_text(event)
    if not text.startswith("/") or len(text) > MAX_COMMAND_CHARS:
        return []
    first, *args = text.split()
    command = first[1:]
    group = str(event["group_id"])
    if command == "server":
        return ["用法：/server"] if args else await servers.report(group)
    if command in ("addserver", "delserver"):
        role = event["sender"].get("role", "member")
        return [await servers.manage(group, role, command, args)]
    return []


async def handle(socket, servers: Servers, event: dict) -> None:
    if event.get("status") == "failed":
        logging.warning("OneBot 请求失败，返回码 %s", event.get("retcode"))
        return
    try:
        pages = await reply(servers, event)
    except sqlite3.Error:
        logging.exception("无法读写服务器列表")
        pages = ["暂时无法读写服务器列表，请稍后再试。"]
    for page in pages:
        await socket.send(json.dumps({
            "action": "send_group_msg",
            "params": {
                "group_id": event["group_id"],
                "message": [{"type": "text", "data": {"text": page}}],
            },
        }, ensure_ascii=False))


async def run(servers: Servers, url: str, token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    while True:
        try:
            async with connect(url, additional_headers=headers, proxy=None) as socket:
                logging.info("已连接 OneBot")
                async for message in socket:
                    try:
                        await handle(socket, servers, json.loads(message))
                    except (KeyError, ValueError, TypeError):
                        logging.warning("已忽略格式异常的 OneBot 事件")
        except (OSError, InvalidHandshake, ConnectionClosed) as exc:
            logging.warning("等待 OneBot 连接：%s", type(exc).__name__)
        await asyncio.sleep(RECONNECT_SECONDS)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(run(Servers(Path("data/servers.sqlite3")), os.environ["ONEBOT_URL"], os.environ["ONEBOT_TOKEN"]))
