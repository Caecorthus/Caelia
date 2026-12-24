import os
import re
import sys
from pathlib import Path


def configure(path: Path, lines: list):
    action, app_id, secret, admins = lines
    settings = dict(line.split("=", 1) for line in path.read_text(encoding="ascii").splitlines() if line)
    if action == "1":
        if not re.fullmatch(r"[0-9]{1,20}", app_id) or not re.fullmatch(r"[A-Za-z0-9_\-+.=/]{8,256}", secret):
            raise SystemExit("Invalid AppID or AppSecret")
        if settings.get("QQ_APP_ID") != app_id:
            settings.pop("QQ_ADMINS", None)
        settings.update(QQ_APP_ID=app_id, QQ_APP_SECRET=secret)
    elif action == "2":
        values = [] if admins == "clear" else admins.lower().split()
        if not settings.get("QQ_APP_ID") or (not values and admins != "clear"):
            raise SystemExit("Configure the app first and provide the full admin list")
        if not all(re.fullmatch(r"[0-9a-f]{20}", value) for value in values):
            raise SystemExit("Invalid administrator ID")
        settings["QQ_ADMINS"] = " ".join(values)
    else:
        raise SystemExit("Unknown action")
    temp = path.with_suffix(".tmp")
    with temp.open("x", encoding="ascii") as output:
        for key, value in settings.items():
            print(f"{key}={value}", file=output)
    os.replace(temp, path)


if __name__ == "__main__":
    configure(Path(".env"), sys.stdin.read(8192).splitlines())
