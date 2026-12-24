# Caelia

独立的 QQ 群 Minecraft Java 版查服机器人。NapCat 负责登录和收发消息，Caelia 通过 OneBot 11 WebSocket 连接它。不需要 AstrBot。

| 群指令 | 谁可以用 | 示例 |
| --- | --- | --- |
| `/server` | 所有群成员 | `/server` |
| `/addserver <名称> <地址>` | 群主、群管理员 | `/addserver 生存服 mc.example.com:25565` |
| `/delserver <名称>` | 群主、群管理员 | `/delserver 生存服` |

每个群有自己的列表，最多 8 个服。名称不能包含空格；同名不会覆盖。域名不写端口时先查 Minecraft SRV 记录，找不到时使用 25565。仅连接公网地址，IPv6 写作 `[地址]:端口`。

```text
🟢 生存服 · 3/64 人 · 23 ms
mc.example.com:25565
玩家 ID：Alex、Steve（仅显示 2 人）

⚪ 建筑服 · 暂无响应
build.example.com
```

延迟是 Bot 发出状态请求到收到完整回复的时间，不是玩家到服务器的延迟。同群 5 秒内复用结果；单服 4 秒超时。人数来自服务器报告，ID 来自公开的 `players.sample`，仅显示符合 Java 版名称格式的 ID，最多 64 个。隐藏和部分公开会分别标注。

## 启动

需要 Docker Compose。首次部署在项目目录生成 `.env`，不要提交或重复生成：

```bash
python3 -c 'import secrets; f=open(".env", "x"); print("WEBUI_TOKEN=" + secrets.token_hex(32), "ONEBOT_TOKEN=" + secrets.token_hex(32), sep="\n", file=f); f.close()'
```

```bash
docker compose up -d --build
```

WebUI 只绑定部署主机的 `127.0.0.1:16099`。在主机上打开 `http://127.0.0.1:16099/webui/`，用 `.env` 中的 `WEBUI_TOKEN` 进入，扫码登录独立 QQ 号，再把它加入群。OneBot 端口 3001 不对外发布。首次登录前，Bot 等待连接属正常现象。

在已信任该 SSH 主机的 Mac 上，也可用以下命令打开隧道和登录页。它会将 WebUI 令牌复制到剪贴板，登录后按回车关闭隧道。把 SSH 目标写入本机 `.login-host` 后可直接双击 `login.command`。

```bash
./login.command 用户名@SSH主机
```

首次登录后在 WebUI 的网络配置确认 WebSocket 服务器 `ws` 已开启，使用数组格式和 `ONEBOT_TOKEN`。如需重启后自动登录，在 WebUI 设置中选择已登录账号。NapCat 是第三方客户端，可能需要手机验证。不要把密码、二维码或令牌发到群里。

## 运维

`caelia_servers` 保存 SQLite 群服列表，`caelia_qq` 和 `caelia_napcat_config` 保存登录状态及配置。保留这三个卷和 `.env`；不要使用 `down -v`。首次登录后，NapCat 会保存账号专属配置，轮换令牌时需同步修改 WebUI 和 `.env`。

仅更新查服逻辑，不打断 QQ 登录：

```bash
docker compose up -d --build --no-deps bot
```

查看连接状态：

```bash
docker compose logs --tail 10 bot
```

## 测试

```bash
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s tests -v
```
