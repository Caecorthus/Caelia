# Caelia

QQ 开放平台的 Minecraft Java 版查服机器人。通过腾讯 [Python SDK](https://github.com/tencent-connect/qqbot-agent-sdk) 连接官方 WebSocket 网关，使用 OpenAPI v2 回复群消息。只需要机器人应用凭据，不登录个人 QQ，不开放入站端口。

在群里 **@Caelia** 后输入指令：

| 群指令 | 谁可以用 | 示例 |
| --- | --- | --- |
| `/ping` | 所有群成员 | `/ping` |
| `/pingip <地址>` | 所有群成员 | `/pingip mc.example.com:25565` |
| `/addserver <名称> <地址>` | 管理员、OP | `/addserver 测试服 2 mc.example.com:25565` |
| `/delserver <名称>` | 管理员、OP | `/delserver 测试服 2` |
| `/shareserver <名称>` | OP | `/shareserver 测试服 2` |
| `/unshareserver <名称>` | OP | `/unshareserver 测试服 2` |
| `/id` | 所有群成员 | 查看自己的身份和授权编号 |
| `/id <QQ号>` | OP | 查询已绑定账号在当前群的授权编号 |
| `/addadmin <QQ号> [授权编号]` | OP | 授予管理员权限 |
| `/deladmin <QQ号>` | OP | 撤销管理员权限 |
| `/addop <QQ号> [授权编号]` | OP | 授予 OP 权限 |
| `/delop <QQ号>` | OP | 撤销 OP 权限 |

`/ping` 查询共享和本群服务器，旧指令 `/server` 仍然可用。`/pingip` 临时查询一个公网地址，不保存；每人每群 5 秒一次。添加时最后一项为地址，前面都是名称，删除或共享时填写完整名称。名称最多 20 个字符，连续空白按一个空格处理，不用加引号。

每个群最多添加 8 个服，同名不会覆盖。域名不写端口时先查 Minecraft SRV 记录，找不到时使用 25565。仅连接公网地址，IPv6 写作 `[地址]:端口`。

### 跨群共享

- 已添加的服默认只在本群可见。OP 在原群发送 `/shareserver 测试服 2`，所有群（包括以后新加入的群）都能用 `/ping` 看到它的地址和状态。全局最多共享 8 个服，共享名称不能重复。
- `/ping` 先按共享顺序显示带「【共享】」标记的服，再按添加顺序显示本群服。名称和地址都相同的只显示一次；同名不同地址的都会显示。共享服只占用原群的本地名额。
- OP 在任意已获授权的群发送 `/unshareserver 测试服 2` 即可取消共享，原群记录不变。要删除原群记录或更换地址，须先取消共享，再在原群用 `/delserver` 删除。

### 查询结果

`/ping`、`/server` 和 `/pingip` 以图片回复，每张最多 4 个服。生成、上传或发送图片失败时，使用同一次查询的结果尝试文字回复。QQ 每次最多允许 5 条回复；如果合并列表后文字仍超长，超长页只省略玩家 ID，图片不受影响。图片在内存中生成，经 QQ 群文件接口上传，无需图床。管理指令和用法提示仍发文字。

<img src="docs/panel.png" width="500" alt="生存服在线 3/64 人，延迟 23 ms，仅显示 Alex、Steve；建筑服暂无响应">

延迟是 Bot 发出状态请求到收到完整回复的时间，不是玩家到服务器的延迟。同群 5 秒内复用结果；单服 4 秒超时。人数来自服务器报告，ID 来自公开的 `players.sample`，仅显示符合 Java 版名称格式的 ID，最多 64 个。隐藏和部分公开会分别标注。

## 开放平台

1. 在 [QQ 机器人开发管理端](https://q.qq.com/qqbot/) 创建或选择机器人，取得 **AppID** 和 **AppSecret（ClientSecret）**。不使用旧版 Bot Token。不要把密钥发到群里或提交到 Git。
2. 配置群聊能力和测试群，确保应用允许 WebSocket 网关连接及 `GROUP_AT_MESSAGE_CREATE` 事件。如果应用要求 IP 白名单，填写部署服务器的出口 IP。仅支持 Webhook 的应用不能直接使用此版本。
3. 按平台要求在「开发设置 → 消息 URL 配置」添加要展示的服务器域名，否则含地址的回复可能被拒绝。参见[群事件](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/send-receive/event.md)和[回复限制](https://github.com/tencent-connect/bot-docs/blob/main/docs/develop/api-v2/server-inter/message/send-receive/send.md)。
4. QQ 客户端的群指令提示来自[指令面板](https://bot.q.qq.com/wiki/develop/api-v2/server-inter/menu-panel/)，不会从机器人代码自动生成。群聊面板的场景为 `group`，与单聊自定义菜单不同。面板只提供入口，管理员权限仍由 Caelia 校验。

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

看到日志「已连接 QQ 开放平台」后，在测试群发送 `@Caelia /ping`。所有回复都使用原消息 ID，不主动推送。

```bash
docker compose logs --tail 10 bot
```

## 管理员与 OP

Caelia 的 OP 可以管理所有已绑定账号的角色、本群服务器和全群共享；管理员只能管理本群服务器。QQ 群主或群管理员不会自动获得 Caelia 的管理权限。

[官方事件](https://bot.q.qq.com/wiki/develop/api-v2/autogen/event/group_at_message_create.html)没有真实 QQ 号。QQ 号是由 OP 核实后登记的账号标识，不能用自报号码登录。每个授权编号只允许绑定一个 QQ 号。**核实 /id 回复对应的发送者后再授权，不要根据转发的编号操作。**

- 首次授权：对方发 `/id`，OP 发 `/addadmin 12345678 对方的授权编号` 或 `/addop 12345678 对方的授权编号`。
- 本群查询：OP 发送 `/id 12345678`，只查询 Caelia 已登记的本群编号，不会列出其他群或跨群编号。旧绑定没有群记录时，请对方在本群发一次 `/id` 再查。仅发送 `/id` 不会把陌生 QQ 号自动绑定给发送者。
- 已绑定：直接按 QQ 号增删权限，如 `/deladmin 12345678`。角色变更对所有已绑定群生效，撤销权限后保留绑定。单独授予的管理员和 OP 权限分别撤销，不能移除最后一位 OP。
- 跨群：平台提供 `union_openid` 时，在已绑定群发一次 `/id`，显示「跨群授权编号」后可在同一统一身份下复用。否则在新群发 `/id`，从已有 OP 权限的群用同一 QQ 号和新编号再绑定一次。
- `QQ_ADMINS` 兼容旧版群级管理员配置，只能通过部署配置撤销；新部署建议留空。角色与绑定保存在 SQLite 卷中。

首次部署由运维在本机核对 `/id` 后执行以下命令，交互输入首位 OP 的 QQ 号和编号。已有 OP 时会拒绝重复初始化。

```bash
docker compose exec bot python -B -c 'from pathlib import Path; from caelia.roles import Roles; Roles(Path("data/servers.sqlite3")).bootstrap(input("QQ: ").strip(), input("ID: ").strip())'
```

### 已部署到 Windows 的快捷配置

针对 `D:\Caelia` 已有 `.env`、`configure.py`、已构建镜像、Python 和 Docker Compose 的主机，可从 Mac 的本地终端运行：

```bash
./setup.command 用户名@SSH主机
```

也可把已信任的 SSH 目标写入本机 `.login-host`，双击 `setup.command`。选 `1` 输入 AppID 和隐藏输入的 AppSecret；选 `2` 替换完整管理员名单，输入 `clear` 清空。脚本通过 SSH 标准输入传递配置，只更新远端 `.env` 并启动或更新 `bot`。更换 AppID 会清空授权名单。SQLite 群服列表保存在 `caelia_servers` 卷中，更新时请保留该卷。

## 测试

Docker 镜像已包含中文字体。本地渲染和测试在 Debian / Ubuntu 上需要 `fonts-noto-cjk`，macOS 使用系统自带的冬青黑体简体中文。

```bash
uv run --no-project --python 3.12 --with-requirements requirements.txt python -m unittest discover -s tests -v
```
