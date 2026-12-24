import asyncio
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .minecraft import Status, parse_address, query

MAX_SERVERS = 8
MAX_MESSAGE_CHARS = 1500
CACHE_SECONDS = 5
SERVER_NAME = re.compile(r"[\w.\-·]{1,20}")


def card(name: str, address: str, status: Status | Exception) -> str:
    if isinstance(status, Exception):
        return f"⚪ {name} · 暂无响应\n{address}"
    if not status.online:
        players = "暂无玩家"
    elif not status.players:
        players = "未公开"
    else:
        players = "、".join(status.players)
        if len(status.players) < status.online:
            players += f"（仅显示 {len(status.players)} 人）"
    return (
        f"🟢 {name} · {status.online}/{status.maximum} 人 · {status.latency_ms} ms\n"
        f"{address}\n玩家 ID：{players}"
    )


def messages(cards: list[str]) -> list[str]:
    pages = []
    page = ""
    for text in cards:
        if page and len(page) + len(text) + 2 > MAX_MESSAGE_CHARS:
            pages.append(page)
            page = ""
        page = f"{page}\n\n{text}" if page else text
    return [*pages, page]


class Servers:
    def __init__(self, path: Path):
        self.path = path
        self.cache = {}
        with closing(sqlite3.connect(path)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS servers ("
                "group_id TEXT, name TEXT, address TEXT, PRIMARY KEY(group_id, name))"
            )

    def list_servers(self, group: str) -> list[tuple[str, str]]:
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT name, address FROM servers WHERE group_id = ? ORDER BY rowid", (group,)
            ).fetchall()

    def change(self, group: str, name: str, address: str | None) -> str:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if address is None:
                result = db.execute("DELETE FROM servers WHERE group_id = ? AND name = ?", (group, name))
                return f"已删除「{name}」。" if result.rowcount else f"本群没有「{name}」。"
            names = {row[0] for row in db.execute("SELECT name FROM servers WHERE group_id = ?", (group,))}
            if name in names:
                return f"「{name}」已存在。要更换地址，请先用 /delserver {name} 删除。"
            if len(names) >= MAX_SERVERS:
                return f"每群最多添加 {MAX_SERVERS} 个服务器。"
            db.execute("INSERT INTO servers VALUES (?, ?, ?)", (group, name, address))
            return f"已添加「{name}」 · {address}\n发送 /server 查看在线情况。"

    async def manage(self, group: str, role: str, command: str, args: list[str]) -> str:
        if role not in ("owner", "admin"):
            return "只有本群群主和管理员可以管理服务器。"
        adding = command == "addserver"
        if len(args) != (2 if adding else 1):
            return "用法：/addserver <名称> <IP或域名[:端口]>" if adding else "用法：/delserver <名称>"
        if not SERVER_NAME.fullmatch(args[0]):
            return "名称限 1–20 个字，可用中英文、数字、下划线、点和短横线。"
        if adding:
            try:
                parse_address(args[1])
            except ValueError:
                return "请填写公网 IP 或域名，可带端口，例如 mc.example.com:25565。"
        result = await asyncio.to_thread(self.change, group, args[0], args[1] if adding else None)
        self.cache.pop(group, None)
        return result

    async def report(self, group: str) -> list[str]:
        if group in self.cache:
            return await asyncio.shield(self.cache[group])
        task = asyncio.create_task(self.fetch(group))
        self.cache[group] = task
        asyncio.get_running_loop().call_later(CACHE_SECONDS, self.expire, group, task)
        return await asyncio.shield(task)

    def expire(self, group: str, task: asyncio.Task) -> None:
        if self.cache.get(group) is task:
            del self.cache[group]

    async def fetch(self, group: str) -> list[str]:
        servers = await asyncio.to_thread(self.list_servers, group)
        if not servers:
            return ["本群还没有服务器。\n管理员可发送 /addserver 生存服 mc.example.com 添加。"]
        statuses = await asyncio.gather(*(query(address) for _, address in servers), return_exceptions=True)
        return messages([card(name, address, status) for (name, address), status in zip(servers, statuses)])
