# Agent Hub

[English](README.md)

一个本地面板，统一查看你在各个**桌面应用**里运行的 AI agent 对话：Codex（ChatGPT 应用）、Claude、Grok Bot、WorkBuddy、Cursor 云端 agent 和 Antigravity。点击卡片就能跳回对应应用里的那个对话。

同时开着十几个 agent、分散在三个应用里时，很难一眼看出哪个在等你回复、哪个刚做完、哪个还在跑。Agent Hub 读取各应用存在本地的数据，把所有对话按状态排进看板，点击卡片就在对应应用里打开那个对话。

## 下载 macOS 桌面版

**[下载 Agent Hub 1.0.12 安装包（M 系列 Mac，.dmg）](https://github.com/sagezhzhz/agent-hub/releases/download/v1.0.12/Agent-Hub-1.0.12-macOS-arm64.dmg)** · [查看最新版本](https://github.com/sagezhzhz/agent-hub/releases/latest)

适用于 **Apple Silicon（M 系列）Mac，macOS 13 及以上**。打开 DMG，将 **Agent Hub** 拖入 **Applications（应用程序）**，以后直接打开应用即可，无需终端、Python 或 Xcode。应用带独立窗口和预编译的灵动岛；关闭窗口后应用继续在后台运行（点 Dock 图标重新打开），按 `⌘Q` 才会退出并停止后台服务。

从 1.0.3 起应用会自动更新（也可在菜单「Agent Hub → 检查更新…」中手动检查）。当前版本已完成 **Developer ID 正式签名和 Apple 公证**，DMG 已附加公证票据。升级前先退出旧版，再替换应用；已有已读记录会保留。暂未提供 Intel Mac 或 Windows 安装包。详见[版本说明与 SHA-256 校验文件](https://github.com/sagezhzhz/agent-hub/releases/tag/v1.0.12)及[桌面版构建说明](desktop/README.md)。

![按状态看板：需要你处理、刚完成 · 未查看、运行中、最近四列](docs/status-board.zh.png)

<img src="docs/sidebar.zh.png" alt="窗口缩窄成侧边栏时，各列竖排成一列" width="300" align="right">

把窗口拖窄，看板会变成一列竖排，可以放在 agent 应用旁边当侧边栏用。

*截图用的是内置的演示数据。*

<br clear="right">


## 功能

- **按状态看板**：四列，依次是「需要你处理 → 刚完成 · 未查看 → 运行中 → 最近」。
- **当前项目**：在按项目看板里给文件夹点 ☆，它就会固定在顶部一排，即使那里没有任何对话在跑。点一下直接进入：Claude 新建一个停在这个文件夹的会话，Antigravity 打开这个项目最近的对话，Cursor 打开这个文件夹，Codex（它的链接不能指定文件夹）只能新建对话。⋯ 菜单里可以换用别的应用或取消。
- **点击跳转**：用各应用自己的链接协议（`codex://`、`claude://`、`grokbot://`、`workbuddy-ai://`、`cursor://`、`antigravity://`）打开对应对话。
- **适配侧边栏**：宽屏四列，半屏两列两行，缩窄放在 agent 应用旁边时变成一列竖排。
- **刘海灵动岛**：在 MacBook 刘海两侧（没有刘海的 Mac 在菜单栏正中）显示有几个 agent 需要你；有新的待处理或刚完成时会自动展开提示，鼠标移上去展开列表，点一行直接跳过去。桌面版已预先编译；从源码运行时需要 Xcode 命令行工具和 macOS 12 以上，首次启动时自动编译一次。
- **小猫状态**：看板和灵动岛里由一只像素小猫来演每个状态：需要你时喵喵叫，刚完成时吃饭、洗脸、伸懒腰，运行中奔跑、扑毛线球，其余时候在垫子上蜷着睡。可以选内置的花色，也可以点右上角「小猫」上传自己猫的照片：会按毛色画成像素小猫。每个状态还能单独换成自己的图片或 GIF，也可以关掉小猫。有对话需要你时，灵动岛会喵一声（真猫录音），不想听可以在「小猫」里关掉。照片只在本机处理；自动抠图需要 macOS 14 及以上。
- **键盘操作**：方向键选择，回车打开，空格预览最后一条消息，`U` 标为已看，`/` 搜索。
- **真实应用图标**：每张卡片显示应用自己的图标和名称，图标取自你 Mac 上已安装的应用。
- **本地只读**：数据不离开你的 Mac，不修改任何应用的数据，不发任何网络请求。
- **中英双语**：跟随系统语言自动切换；在网址后加 `?lang=zh` 或 `?lang=en` 可以手动指定。
- **零依赖**：纯 Python（只用标准库）加一个 HTML 页面，支持浅色和深色模式。

## 从源码运行的环境要求

- macOS
- Python 3.8 及以上（Xcode 命令行工具自带的就可以）
- 至少装了下面其中一个应用：
  - **ChatGPT 桌面版**里的 Codex（读取 `~/.codex`）
  - **Claude 桌面版** Code 页面的会话（读取 `~/Library/Application Support/Claude/claude-code-sessions`）
  - **Grok Bot 桌面版**（读取 `~/Library/Application Support/Grok Bot`）
  - **WorkBuddy 桌面版**（读取 `~/.workbuddy-ai`，国内版读取 `~/.workbuddy`）
  - **Cursor** 的 Agents 窗口里的云端 agent（读取 Cursor 在 `~/Library/Application Support/Cursor` 里缓存的 agent 列表）。编辑器里的本地对话暂不支持。
  - **Antigravity 桌面应用**（读取 `~/.gemini/antigravity`）

没装的应用会自动跳过。

## 从源码运行

```bash
git clone https://github.com/sagezhzhz/agent-hub.git
cd agent-hub
python3 agent_hub.py
```

浏览器会自动打开 `http://127.0.0.1:47321`。使用期间保持终端窗口开着，按 `Ctrl+C` 退出。

也可以在访达里双击 **`启动 Agent Hub.command`**。第一次打开时 macOS 可能要求确认：右键选「打开」即可。

可选参数：

- `python3 agent_hub.py --check`：逐个列出每个应用的安装位置、版本、跳转链接和读到的对话数量，然后退出
- `AGENT_HUB_PORT=8000 python3 agent_hub.py`：从另一个端口开始（端口被占用时自动用下一个空闲端口；面板已经在运行时，直接打开已有的那个）
- `python3 agent_hub.py --no-open`：不自动打开浏览器
- `python3 agent_hub.py --no-island`：不显示刘海灵动岛
- `python3 agent_hub.py --demo`：显示虚构的示例对话，不读取你的应用（点击不会打开应用，也不会记录已读），适合先看看效果或截图

## 状态是怎么判断的

| 状态 | Codex | Claude | Grok Bot | WorkBuddy | Cursor | Antigravity |
|---|---|---|---|---|---|---|
| 运行中 | 最近一轮已开始、还没结束 | 你发了消息，这一轮还没结束 | — | 任务在规划或执行中 | agent 在创建或运行中 | agent 正在工作 |
| 需要你处理 | Codex 本地数据里没有这项 | 会话在等你输入或确认 | Bot 在等你回复 | 任务在等你输入 | agent 在等你操作 | 它在问你问题（问题卡片，或 24 小时内以提问结尾、你还没打开看过的回复），或在等你批准、审阅 |
| 刚完成 · 未查看 | 在你上次从面板打开之后又完成了 | 在你上次在 Claude 里查看之后又完成了 | 有未读消息，或在你上次查看之后有新动态 | 在你上次从面板打开之后又完成了 | 未读，或在你上次查看之后有新动态 | 被标为未读，或在你上次在 Antigravity 里查看之后有变化 |

你在面板里打开过（或按 `U` 标为已看）的对话，会记在脚本旁边的 `agent_hub_state.json` 里。你换的小猫存在旁边的 `agent_hub_cat/`，照片本身不保存，只留做好的小猫图。此外只会把各应用图标转成 PNG 缓存到 `~/Library/Caches/agent-hub`。第一次启动时，只把最近 6 小时内完成的对话算作未查看，避免历史对话一下子全涌进这一列。

桌面版的已读记录保存在 `~/Library/Application Support/Agent Hub/`，更新或替换应用时会保留。桌面版日志可从菜单栏 **Agent Hub → 打开日志** 查看。

## 排查问题

先运行自检：

```bash
python3 agent_hub.py --check
```

| 看到的结果 | 含义 |
|---|---|
| `app: not found` | 没装这个应用，或者 Spotlight 找不到它。对话照样能列出，只是图标退回字母徽标 |
| `data: 0 conversations` | 还没有对话，或者你这个版本的应用把数据存在别处 |
| `UNRECOGNIZED FORMAT` | 应用改了存储格式。面板其他部分照常工作，请提 Issue 并附上自检输出 |
| `link: … NOT registered` | 点卡片跳不到这个应用，通常是应用的版本不同，请提 Issue |
| 页面顶部显示「读取 … 失败」 | 和 `UNRECOGNIZED FORMAT` 一样，只是显示在页面上 |
| 双击 `.command` 文件被拦截 | 右键选「打开」一次即可 |

碰到问题时请[提 Issue](https://github.com/sagezhzhz/agent-hub/issues/new/choose)，并贴上 `--check` 的输出。输出里只有应用版本、安装位置和对话数量，不包含对话标题或内容。

## 接入更多应用

每个应用就是 `agent_hub.py` 里的一个读取函数，加上 `APPS` 里的一项配置，页面会自动显示，详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 已知限制

- Antigravity 没有直达单个对话的链接，所以 Agent Hub 会先把 Antigravity 切到前台，再点开侧边栏里的那个对话。这需要给 Agent Hub 开辅助功能权限（系统设置 → 隐私与安全性 → 辅助功能；从源码运行时是运行它的终端），第一次点击时 macOS 会询问；没有权限时灵动岛会提示，并可直接打开设置。没开权限，或那个对话不在侧边栏里（项目折叠、藏在 “Show More” 里）时，只会把 Antigravity 切到前台。
- 这些应用没有为此提供公开接口。Agent Hub 读的是它们的本地存储格式，应用更新后格式可能变化，到时某一列可能读不出数据，需要更新读取代码。欢迎提 Issue 和 PR。
- Claude 的普通聊天记录存在云端，所以只列出 Claude **Code** 页面的会话。
- Codex 本地没有记录「等你批准操作」，所以 Codex 的会话不会出现在「需要你处理」里。
- Codex 本地没有可靠的已读标记，所以只有通过面板打开过的才算「已看」。

## 安全

服务只监听 `127.0.0.1`。页面只能按「应用 + 会话 ID」请求打开对话，由服务端校验 ID 并自己拼出跳转链接，并拒绝来自其他网页的请求。

## 声明

Agent Hub 是独立项目，与 OpenAI、Anthropic、xAI、腾讯、Anysphere、Google 没有任何关联，也未获得它们的认可。文中提到的产品名称仅用于说明兼容性。应用本身不内置任何商标图标：界面上的图标是运行时从你 Mac 上已安装的应用里读取的，没装的应用显示字母徽标。`site/` 下的落地页使用了这些应用的图标，仅用于说明兼容性。

## 许可证

[Apache-2.0](LICENSE)
