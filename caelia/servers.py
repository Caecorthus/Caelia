import asyncio
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .minecraft import parse_address, query
from .panel import Panel, ServerCard
from .roles import Roles

MAX_SERVERS = 8
# QQ allows five replies per message. Even the longest two cards fit in one text fallback.
MAX_MESSAGE_CHARS = 3000 - 1  # Reserve the newline after QQ's automatic mention.
MAX_CARDS_PER_PANEL = 4
CACHE_SECONDS = 5
MAX_RECENT_CHECKS = 32
SERVER_NAME = re.compile(r"[\w.\-· ]{1,20}")
ADDRESS_HINT = "请填写公网 IP 或域名，可在冒号后指定端口。"


async def query_card(name: str, address: str, endpoint: tuple[str, int | None]) -> ServerCard:
    try:
        status = await query(*endpoint)
    except Exception:
        status = None
    return ServerCard(name, address, status)


def messages(cards: list[ServerCard]) -> list[Panel]:
    pages = []
    page = Panel(())
    for card in cards:
        candidate = Panel((*page.cards, card))
        if len(candidate.cards) > MAX_CARDS_PER_PANEL or len(candidate.text) > MAX_MESSAGE_CHARS:
            pages.append(page)
            page = Panel((card,))
        else:
            page = candidate
    return [*pages, page]


class Servers:
    def __init__(self, path: Path):
        self.path = path
        self.roles = Roles(path)
        self.cache = {}
        self.recent_checks = set()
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
            return f"已添加「{name}」。\n发送 /ping 查看在线情况。"

    async def manage(self, group: str, command: str, args: list[str]) -> str:
        address = None
        if command == "addserver":
            if len(args) < 2:
                return "用法：/addserver <名称> <IP或域名[:端口]>"
            *args, address = args
            try:
                parse_address(address)
            except ValueError:
                return f"名称可以含空格，最后一项是地址。{ADDRESS_HINT}"
        elif not args:
            return "用法：/delserver <名称>"
        name = " ".join(args)
        if not SERVER_NAME.fullmatch(name):
            return "名称限 1–20 个字，可用中英文、数字、空格、下划线、点和短横线。"
        result = await asyncio.to_thread(self.change, group, name, address)
        self.cache.pop(group, None)
        return result

    async def check_ip(self, group: str, member: str, address: str) -> str | Panel:
        try:
            endpoint = parse_address(address)
        except ValueError:
            return ADDRESS_HINT
        key = (group, member)
        if key in self.recent_checks or len(self.recent_checks) >= MAX_RECENT_CHECKS:
            return f"查询较频繁，请 {CACHE_SECONDS} 秒后再试。"
        self.recent_checks.add(key)
        asyncio.get_running_loop().call_later(CACHE_SECONDS, self.recent_checks.discard, key)
        card = await query_card("单服查询", address, endpoint)
        return Panel((card,))

    async def report(self, group: str) -> list[str | Panel]:
        if group in self.cache:
            return await asyncio.shield(self.cache[group])
        task = asyncio.create_task(self.fetch(group))
        self.cache[group] = task
        asyncio.get_running_loop().call_later(CACHE_SECONDS, self.expire, group, task)
        return await asyncio.shield(task)

    def expire(self, group: str, task: asyncio.Task) -> None:
        if self.cache.get(group) is task:
            del self.cache[group]

    async def fetch(self, group: str) -> list[str | Panel]:
        servers = await asyncio.to_thread(self.list_servers, group)
        if not servers:
            return ["本群还没有服务器。\n管理员可发送 /addserver <名称> <地址> 添加。"]
        cards = await asyncio.gather(*(query_card(name, addr, parse_address(addr)) for name, addr in servers))
        return messages(cards)
