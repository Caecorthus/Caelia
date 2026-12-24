# Caelia

QQ 开放平台的 Minecraft Java 版查服机器人。通过腾讯 [Python SDK](https://github.com/tencent-connect/qqbot-agent-sdk) 连接官方 WebSocket 网关，使用 OpenAPI v2 回复群消息。只需要机器人应用凭据，不登录个人 QQ，不开放入站端口。

在群里 **@Caelia** 后输入指令：

| 群指令 | 谁可以用 | 示例 |
| --- | --- | --- |
| `/server` | 所有群成员 | `/server` |
| `/addserver <名称> <地址>` | 本群已授权管理员 | `/addserver 生存服 mc.example.com:25565` |
| `/delserver <名称>` | 本群已授权管理员 | `/delserver 生存服` |

每个群有自己的列表，最多 8 个服。名称不能包含空格；同名不会覆盖。域名不写端口时先查 Minecraft SRV 记录，找不到时使用 25565。仅连接公网地址，IPv6 写作 `[地址]:端口`。

```text
🟢 生存服 · 3/64 人 · 23 ms
mc.example.com:25565
玩家 ID：Alex、Steve（仅显示 2 人）

⚪ 建筑服 · 暂无响应
build.example.com
```

延迟是 Bot 发出状态请求到收到完整回复的时间，不是玩家到服务器的延迟。同群 5 秒内复用结果；单服 4 秒超时。人数来自服务器报告，ID 来自公开的 `players.sample`，仅显示符合 Java 版名称格式的 ID，最多 64 个。隐藏和部分公开会分别标注。

## 开放平台

1. 在 [QQ 机器人开发管理端](https://q.qq.com/qqbot/) 创建或选择机器人，取得 **AppID** 和 **AppSecret（ClientSecret）**。不使用旧版 Bot Token。不要把密钥发到群里或提交到 Git。
2. 配置群聊能力和测试群，确保应用允许 WebSocket 网关连接及 `GROUP_AT_MESSAGE_CREATE` 事件。如果应用要求 IP 白名单，填写部署服务器的出口 IP。仅支持 Webhook 的应用不能直接使用此版本。
3. 按平台要求在「开发设置 → 消息 URL 配置」添加要展示的服务器域名，否则含地址的回复可能被拒绝。参见[群事件](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/send-receive/event.md)和[回复限制](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/send-receive/send.md)。

## 部署

需要 Docker Compose。在部署目录新建仅运维人员可读的 `.env`，填入真实值：

```dotenv
QQ_APP_ID=应用ID
QQ_APP_SECRET=应用密钥
QQ_ADMINS=
```

```bash
docker compose up -d --build
```

看到日志「已连接 QQ 开放平台」后，在测试群发送 `@Caelia /server`。所有回复都使用原消息 ID，不主动推送。

```bash
docker compose logs --tail 10 bot
```

## 管理员

普通 QQ 群的官方消息只提供 `group_openid` 和 `author.member_openid`，没有群主或管理员角色。Caelia 不自动授权拉机器人进群的人。首次部署时任何人都不能增删。

1. 请指定的管理员在目标群发送 `@Caelia /addserver`，机器人会回复该成员在本群的 20 位授权编号。
2. 由部署者核实群内发送者及对应的机器人回复。编号是公开标识，不是密码，不能通过在群里发送编号获得权限。
3. 将编号写入 `QQ_ADMINS`，多个编号用空格分隔。换群需单独授权，群管理员变更时需手动撤销旧编号。修改后重新创建容器：

```bash
docker compose up -d --no-build bot
```

### 已部署到 Windows 的快捷配置

针对 `D:\Caelia` 已有 `.env`、`configure.py`、已构建镜像、Python 和 Docker Compose 的主机，可从 Mac 的本地终端运行：

```bash
./setup.command 用户名@SSH主机
```

也可把已信任的 SSH 目标写入本机 `.login-host`，双击 `setup.command`。选 `1` 输入 AppID 和隐藏输入的 AppSecret；选 `2` 替换完整管理员名单，输入 `clear` 清空。脚本通过 SSH 标准输入传递配置，只更新远端 `.env` 并启动或更新 `bot`。更换 AppID 会清空授权名单。SQLite 群服列表保存在 `caelia_servers` 卷中，更新时请保留该卷。

## 测试

```bash
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s tests -v
```
