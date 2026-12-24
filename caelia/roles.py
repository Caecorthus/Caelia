import hashlib
import re
import sqlite3
from contextlib import closing
from pathlib import Path

ROLE_COMMANDS = {"/addadmin": "admin", "/deladmin": "admin", "/addop": "op", "/delop": "op"}
SHARE_COMMANDS = {"/shareserver", "/unshareserver"}
QQ_NUMBER = re.compile(r"[1-9][0-9]{4,11}")
IDENTITY = re.compile(r"[0-9a-f]{20}")


def admin_id(group: str, member: str) -> str:
    # Public identifier, not a credential. Only trust IDs computed from QQ events.
    return hashlib.sha256(f"{group}:{member}".encode()).hexdigest()[:20]


class Roles:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript(
                "CREATE TABLE IF NOT EXISTS identities (identity TEXT PRIMARY KEY, qq TEXT NOT NULL);"
                "CREATE TABLE IF NOT EXISTS roles (qq TEXT, role TEXT, PRIMARY KEY(qq, role));"
                "CREATE TABLE IF NOT EXISTS group_ids ("
                "group_id TEXT NOT NULL, identity TEXT NOT NULL, local_id TEXT NOT NULL, "
                "PRIMARY KEY(group_id, identity));"
            )

    def bootstrap(self, qq: str, identity: str) -> None:
        if not QQ_NUMBER.fullmatch(qq) or not IDENTITY.fullmatch(identity):
            raise ValueError("Invalid QQ number or identity")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM roles WHERE role = 'op'").fetchone():
                raise ValueError("An OP already exists")
            db.execute("INSERT INTO identities VALUES (?, ?)", (identity, qq))
            db.execute("INSERT INTO roles VALUES (?, 'op')", (qq,))

    def authorize(
        self, group: str, member: str, union: str | None, command: str, args: list[str], admins: set[str]
    ) -> str | None:
        local = admin_id(group, member)
        identity = admin_id("union", union) if union else local
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            accounts = db.execute(
                "SELECT DISTINCT qq FROM identities WHERE identity IN (?, ?)", (local, identity)
            ).fetchall()
            if len(accounts) > 1:
                return "本群编号和跨群身份绑定冲突，请联系部署者核实。"
            roles = set()
            if accounts:
                qq = accounts[0][0]
                if union:
                    db.execute("INSERT OR IGNORE INTO identities VALUES (?, ?)", (identity, qq))
                roles = {row[0] for row in db.execute("SELECT role FROM roles WHERE qq = ?", (qq,))}
            if accounts or (command == "/id" and not args) or command in ("/addserver", "/delserver"):
                db.execute(
                    "INSERT OR REPLACE INTO group_ids (group_id, identity, local_id) VALUES (?, ?, ?)",
                    (group, identity, local),
                )
            if command == "/id":
                if args:
                    if "op" not in roles:
                        return "仅 OP 可以查询他人的本群授权编号。"
                    return lookup_group_id(db, group, args)
                label = "OP" if "op" in roles else "管理员" if roles or local in admins else "成员"
                scope = "跨群" if union else "本群"
                return f"Caelia · {label}\n{scope}授权编号：{identity}"
            if command in ROLE_COMMANDS:
                if "op" not in roles:
                    return "仅 OP 可以管理权限。"
                return change_role(db, command, args)
            if command in SHARE_COMMANDS and "op" not in roles:
                return "仅 OP 可以管理全群共享服务器。"
            if not roles and local not in admins:
                return f"仅限已授权的管理员和 OP。\n你的授权编号：{identity}"
            return None


def lookup_group_id(db: sqlite3.Connection, group: str, args: list[str]) -> str:
    if len(args) != 1 or not QQ_NUMBER.fullmatch(args[0]):
        return "用法：/id <QQ号>"
    rows = db.execute(
        "SELECT DISTINCT local_id FROM group_ids JOIN identities USING (identity) "
        "WHERE group_id = ? AND qq = ? LIMIT 2",
        (group, args[0]),
    ).fetchall()
    if not rows:
        return "本群暂无该 QQ 号的绑定记录。请让对方在本群发送 /id，首次授权还需 OP 核实绑定。"
    if len(rows) > 1:
        return "本群有多个编号绑定了该 QQ 号，请让对方发送 /id 核实。"
    return f"QQ：{args[0]}\n本群授权编号：{rows[0][0]}"


def change_role(db: sqlite3.Connection, command: str, args: list[str]) -> str:
    adding = command.startswith("/add")
    if len(args) not in ((1, 2) if adding else (1,)) or not QQ_NUMBER.fullmatch(args[0]):
        return f"用法：{command} <QQ号>" + (" [授权编号]" if adding else "")
    qq, role = args[0], ROLE_COMMANDS[command]
    label = "OP" if role == "op" else "管理员"
    if adding:
        if len(args) == 2:
            identity = args[1].lower()
            if not IDENTITY.fullmatch(identity):
                return "授权编号格式不正确，请让对方发送 /id。"
            owner = db.execute("SELECT qq FROM identities WHERE identity = ?", (identity,)).fetchone()
            if owner and owner[0] != qq:
                return "该编号已绑定其他 QQ 号，未更改权限。"
            if not owner and role == "admin" and db.execute(
                "SELECT 1 FROM roles WHERE qq = ? AND role = 'op'", (qq,)
            ).fetchone():
                return "该账号已有 OP 权限，绑定新身份请使用 /addop。"
            db.execute("INSERT OR IGNORE INTO identities VALUES (?, ?)", (identity, qq))
        if not db.execute("SELECT 1 FROM identities WHERE qq = ?", (qq,)).fetchone():
            return f"首次授权请核实对方的 /id 回复，再发送 {command} {qq} <授权编号>。"
        db.execute("INSERT OR IGNORE INTO roles VALUES (?, ?)", (qq, role))
        return f"已为 {qq} 授予{label}权限，所有已绑定群生效。"
    if not db.execute("SELECT 1 FROM roles WHERE qq = ? AND role = ?", (qq, role)).fetchone():
        return f"{qq} 没有单独授予的{label}权限。"
    if role == "op" and not db.execute("SELECT 1 FROM roles WHERE role = 'op' AND qq != ?", (qq,)).fetchone():
        return "不能移除最后一位 OP。"
    db.execute("DELETE FROM roles WHERE qq = ? AND role = ?", (qq, role))
    return f"已撤销 {qq} 的{label}权限，所有已绑定群生效。"
