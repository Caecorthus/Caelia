import asyncio
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .minecraft import parse_address, query
from .panel import MAX_MESSAGE_CHARS, Panel, ServerCard
from .roles import SHARE_COMMANDS, Roles

MAX_SERVERS = 8
MAX_REPLIES = 5  # QQ's per-message reply limit.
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
        if len(candidate.cards) > MAX_CARDS_PER_PANEL or len(candidate.full_text) > MAX_MESSAGE_CHARS:
            pages.append(page)
            page = Panel((card,))
        else:
            page = candidate
    if len(pages) < MAX_REPLIES:
        return [*pages, page]
    # Two full lists can exceed QQ's reply limit. Keep every ID in the images.
    return [Panel(tuple(cards[i:i + MAX_CARDS_PER_PANEL])) for i in range(0, len(cards), MAX_CARDS_PER_PANEL)]


def change_sharing(db: sqlite3.Connection, group: str, command: str, name: str) -> str:
    if command == "/unshareserver":
        result = db.execute("DELETE FROM shared_servers WHERE name = ?", (name,))
        if not result.rowcount:
            return f"没有名为「{name}」的共享服务器。"
        return f"已取消「{name}」的全群共享，原群记录已保留。"
    if not db.execute("SELECT 1 FROM servers WHERE group_id = ? AND name = ?", (group, name)).fetchone():
        return f"本群没有「{name}」。请先用 /addserver 添加。"
    names = {row[0] for row in db.execute("SELECT name FROM shared_servers")}
    if name in names:
        return f"已有名为「{name}」的共享服务器，未覆盖。"
    if len(names) >= MAX_SERVERS:
        return f"最多共享 {MAX_SERVERS} 个服务器。"
    db.execute("INSERT INTO shared_servers (name, group_id) VALUES (?, ?)", (name, group))
    return f"已将「{name}」共享到所有群。发送 /ping 查看在线情况。"


class Servers:
    def __init__(self, path: Path):
        self.path = path
        self.roles = Roles(path)
        self.cache = {}
        self.recent_checks = set()
        with closing(sqlite3.connect(path)) as db:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS servers ("
                "group_id TEXT, name TEXT, address TEXT, PRIMARY KEY(group_id, name));"
                "CREATE TABLE IF NOT EXISTS shared_servers ("
                "name TEXT PRIMARY KEY, group_id TEXT NOT NULL, "
                "FOREIGN KEY(group_id, name) REFERENCES servers(group_id, name));"
            )

    def list_servers(self, group: str) -> list[tuple[str, str]]:
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN")
            shared = db.execute(
                "SELECT name, address FROM shared_servers AS s JOIN servers USING (group_id, name) ORDER BY s.rowid"
            ).fetchall()
            local = db.execute(
                "SELECT name, address FROM servers WHERE group_id = ? ORDER BY rowid", (group,)
            ).fetchall()
        return [(f"【共享】{name}", address) for name, address in shared] + [row for row in local if row not in shared]

    def change(self, group: str, command: str, name: str, address: str | None) -> str:
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("BEGIN IMMEDIATE")
            if command in SHARE_COMMANDS:
                return change_sharing(db, group, command, name)
            if command == "/delserver":
                try:
                    result = db.execute("DELETE FROM servers WHERE group_id = ? AND name = ?", (group, name))
                except sqlite3.IntegrityError:
                    return f"「{name}」正在全群共享。请 OP 先发送 /unshareserver {name}。"
                return f"已删除「{name}」。" if result.rowcount else f"本群没有「{name}」的本地记录。"
            names = {row[0] for row in db.execute("SELECT name FROM servers WHERE group_id = ?", (group,))}
            if name in names:
                return f"「{name}」已存在。要更换地址，请先用 /delserver {name} 删除。"
            if len(names) >= MAX_SERVERS:
                return f"每群最多添加 {MAX_SERVERS} 个服务器。"
            db.execute("INSERT INTO servers VALUES (?, ?, ?)", (group, name, address))
            return f"已添加「{name}」。\n发送 /ping 查看在线情况。"

    async def manage(self, group: str, command: str, args: list[str]) -> str:
        address = None
        if command == "/addserver":
            if len(args) < 2:
                return "用法：/addserver <名称> <IP或域名[:端口]>"
            *args, address = args
            try:
                parse_address(address)
            except ValueError:
                return f"名称可以含空格，最后一项是地址。{ADDRESS_HINT}"
        elif not args:
            return f"用法：{command} <名称>"
        name = " ".join(args)
        if not SERVER_NAME.fullmatch(name):
            return "名称限 1–20 个字，可用中英文、数字、空格、下划线、点和短横线。"
        result = await asyncio.to_thread(self.change, group, command, name, address)
        if command in SHARE_COMMANDS:
            self.cache.clear()
        else:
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
