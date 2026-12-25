# TAW — 可信的智能体工作台

**一个在你自己电脑上运行的 AI 助手，帮你处理代码和文档。它先提议，你批准了才动手；它给出的引用会被核对；模型随你选。**

[English](README.md) · **简体中文**

[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)
![Status: alpha](https://img.shields.io/badge/status-alpha%200.2.2-orange.svg)

把 TAW 指向一个文件夹，它就能阅读、搜索里面的内容并回答问题，还会提出修改建议，由你逐条批准。终端和网页都能用。
它在你的电脑上运行，用你自己的 API 密钥：不用注册账号，没有云端服务，它保存的所有东西都在 `~/.taw` 里。

终端和网页都支持英文和简体中文（`taw lang en|zh` 切换）。

![网页上修一个 bug 的全过程：智能体读项目、说明原因，提议改 invoice/totals.py 里的一行，然后停下等待；点"批准并写入"后才写文件，最后的回答带 4 处引用，全部核对无误。](media/demo.gif)

*用 qwen3.6-plus 真实跑过的一次任务，录制时按运行记录回放。原本用时 23 秒，动图里缩短了等待时间。*

**目录：** [为什么选 TAW](#为什么选-taw) · [适合谁](#适合谁) · [快速上手](#快速上手) ·
[前五分钟](#前五分钟) · [常用命令](#常用命令) · [实测数据](#实测数据) · [工作原理](#工作原理) · [使用指南](#使用指南) ·
[参与贡献](#参与贡献) · [安全](#安全)

## 为什么选 TAW

| | 对你意味着什么 |
| --- | --- |
| **不经你同意，什么都不改** | 改文件、记笔记、新增技能、可能改东西的 MCP 调用，全都只是*提议*。你先看到确切的改动（diff）或调用参数。批准只对这一份改动有效；写入后会回读确认，也可以撤销。 |
| **答案可以核对** | 每个 `路径:起始行-结束行` 形式的引用，都会对照文件本身、以及这次任务实际读过的内容来检查。引用错了，或者引用了根本没打开过的文件，会先退回给模型重答一次，再交给你。 |
| **什么模型都能用，包括国内厂商** | 支持 OpenAI 兼容接口和 Anthropic 原生协议。内置 DeepSeek、通义千问（百炼）、Kimi、智谱 GLM、硅基流动、OpenAI、Anthropic、OpenRouter、Ollama、LM Studio 的预设。粘贴密钥，TAW 会自己认出是哪家的。 |
| **日常任务更省 Token** | 同一个模型、同样的日常任务，输入 Token 约为普通 LangGraph 写法的 1/20。在大型代码库上花费基本持平（[看数据](#实测数据)）。 |
| **大问题可以派助手** | 模型可以把一个问题里互不相干的几块，分给最多 3 个只读助手同时去看；你也可以自己打开或关掉。每个助手在做什么都看得见，报告也能点开看（[怎么用](#使用指南)）。 |
| **任务不会丢** | 每一步都会保存。不管是停下来等你批准、网络断了、合上笔记本，还是服务商余额用完，任务都能从原处接着跑，或者换到另一个已保存的服务商继续。 |
| **方便扩展** | 在项目里放一个 `SKILL.md` 或 `AGENTS.md`，接入 MCP 服务，或者用 `taw -p --json` 和 HTTP 任务接口写脚本调用。 |

## 适合谁

**适合你，如果你想要：**

- 一个用你自己的密钥、在你自己的文件上工作、写入前一定先问你的助手；
- 对代码库或一堆文档提问时，答案能指向真实存在、可以打开的行；
- 像用 OpenAI 或 Claude 一样方便地用 DeepSeek、通义千问或本地模型；
- 一个小而好读的 Python 代码库，拿来搭自己的智能体。

**暂时还不适合，如果你需要：**

- 在大型代码库上长时间无人值守地写代码：这种场景下它解决的任务数和普通 LangGraph 智能体差不多，并没有更多（[见下方 SWE-bench](#实测数据)）；
- DeepSeek、通义千问、Ollama 以外、已经实战验证过的服务商：其他预设目前只有离线测试覆盖；
- 在 Windows 上日常使用：TAW 能在 Windows 上启动，离线测试在 Windows 的 CI（自动化检查）里也全部通过，但这一项还不拦提交，也还没人在 Windows 上真正用它干过活。

## 快速上手

需要 Python 3.12 以上。不需要 Node：网页已经预先构建好了。

**1. 安装**

```bash
git clone https://github.com/JackZeng1057/trustworthy-agent-workspace.git
cd trustworthy-agent-workspace
uv sync --extra all                         # 终端对话 + 网页 + MCP（推荐）
```

只想要其中一个？只装那一部分：

| 你想要 | 用 uv | 用 pip |
|---|---|---|
| 终端对话和网页（含 MCP） | `uv sync --extra all` | `pip install -e ".[all]"` |
| 只要终端对话 | `uv sync --extra cli` | `pip install -e ".[cli]"` |
| 只要网页 | `uv sync --extra web` | `pip install -e ".[web]"` |

三种装法里智能体本身完全一样，差别只有几 MB。没装的那部分不影响其他 `taw` 命令（`taw -p`、`taw provider` 等照常能用），用到它时会提示一行安装命令。
`cli` 或 `web` 想接 MCP 服务就再加 `--extra mcp`；需要本地向量检索/重排序再加 `--extra models`。

没有 [uv](https://docs.astral.sh/uv/)？用普通的 pip 也行，下面的命令去掉 `uv run` 即可：

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[all]"
source .venv/bin/activate
```

电脑上没装 Python？到 [Releases 页面](https://github.com/JackZeng1057/trustworthy-agent-workspace/releases)下载对应平台（macOS、Linux、Windows）的 zip，里面自带 Python：解压到任意位置，运行 `taw/taw`（Windows 上是 `taw\taw.cmd`）。macOS 不让打开时，看包里的 `README.txt`。想自己打包：`uv run python scripts/build_portable.py all`。

**2. 连接模型。** 按提示粘贴 API 密钥。TAW 会认出是哪家的密钥（DeepSeek、百炼、Kimi……），挑一个这把密钥能调用的模型，按回车就切换过去：

```bash
uv run taw provider add                    # 输入密钥时不回显，也不会留在 shell 历史里
uv run taw doctor                          # 显示当前模型、密钥来源、工作区和可选组件
```

更喜欢用环境变量？`export TAW_PROVIDER_BASE_URL=https://api.deepseek.com TAW_API_KEY=... TAW_MODEL=deepseek-flash`
适用于任何 OpenAI 兼容接口。要试一个中转站或新接口？先跑 `uv run taw probe`：它会发几次小的真实请求（约 1 万 Token），检查工具调用和缓存是否正常。

**3. 开始用**

```bash
uv run taw --workspace path/to/project     # 终端对话：支持 Tab 补全，/help 看帮助
uv run taw -p "重试逻辑在哪里？" --workspace path/to/project   # 问一个问题，拿一个答案
TAW_WORKSPACES=$PWD uv run taw serve       # 网页在 http://127.0.0.1:8000/，任务接口在同一处
```

`taw serve` 和 `taw-api` 是同一个东西。`TAW_WORKSPACES` 写网页可以操作的文件夹（多个用 `:` 隔开）。

## 前五分钟

1. **问代码。** `taw -p "登录是怎么实现的？" --workspace .` 答案会引用类似 `src/auth.py:40-58` 的行，下面有一行告诉你每条引用是否都和文件对得上。
2. **让它改代码。** 在对话里用 `/work` 切到工作模式，然后说"修一下 paginate() 里差一的错误"。智能体会停在一个带 diff 的提议上，你批准或拒绝；批准之前什么都不会写入。
3. **撤回改动。** `/actions` 列出已写入的改动，`/rollback` 撤销其中一条。网页上在"文件操作"页；脚本里用 `taw action list | rollback ID`。
4. **教它你的项目。** 把规则写进 `AGENTS.md`，或者把操作手册放到 `.agent/skills/<名字>/SKILL.md`。下一个任务就会用上。
5. **用脚本调用。** `taw -p "..." --json` 以 JSON 输出答案、状态、错误、任务编号和 Token 用量。
   `--expect`、`--min-chars`、`--json-keys` 可以在答案缺了你要的内容时让命令返回失败。

## 常用命令

最常用的命令都在这里。终端对话里的命令以 `/` 开头；很多也能直接在 shell 里用 `taw …` 运行。对话里输入 `/help`、或运行 `taw --help` 能看到全部命令，[使用指南](#使用指南)里的"全部命令"也有完整列表。

**在 shell 里**

| 命令 | 做什么 |
|---|---|
| `taw` | 在当前文件夹打开终端对话（换文件夹用 `--workspace 路径`） |
| `taw -c` | 接着上一次的对话 |
| `taw -p "问题"` | 问一个问题、打印答案；脚本里加 `--json` |
| `taw serve` | 打开网页 `http://127.0.0.1:8000/` |
| `taw provider add` | 接入模型：粘贴密钥，自动认出服务商并选好模型 |
| `taw provider list` / `use 名字` | 列出保存的服务商 / 切换到某一个 |
| `taw config` | 查看每项模型设置来自哪里（不会显示密钥本身） |
| `taw doctor` | 检查环境：模型、密钥、工作区和可选组件 |
| `taw probe` | 发几次小的真实请求（约 1 万 Token），确认服务商能用 |
| `taw mcp add 名字 命令 [参数…]` | 添加 MCP 服务；只读的用 `add-readonly`，删除用 `remove 名字` |
| `taw action list` / `rollback 编号` | 查看 TAW 写入过的文件修改 / 撤销一处 |
| `taw lang zh` | 界面切成中文（`en` 切回英文） |

**在终端对话里**

| 命令 | 做什么 |
|---|---|
| `/work 任务` | 做会改文件的任务；默认每处修改都等你批准 |
| `/research 任务` · `/docs 任务` | 查证资料并给出处 · 写文档 |
| `/permissions observe\|propose\|execute-safe` | 只读 · 每处修改都要批准（默认） · 新建纯文档直接写入，其他仍要批准 |
| `/actions` · `/rollback 编号` | 看文件修改记录 · 撤销一处 |
| `/model` · `/model 名字` · `/model auto` | 看模型和各自战绩 · 固定一个 · 交回自动选择 |
| `/agents auto\|on\|off` | 助手：模型自己决定（默认） · 每个问题都派 · 不派 |
| `/provider` · `/provider use 名字` | 看保存的服务商 · 切换服务商 |
| `/attach 路径` | 下一个问题附带一个文件（文本或图片） |
| `/memory` · `/remember 文本` · `/forget 编号` | 看记住了什么 · 记一句话 · 忘掉一条 |
| `/skills` · `/instructions` | 正在用的技能 · 每个任务都会带上的项目规则 |
| `/mcp` · `/tools` | MCP 服务及状态 · 智能体能用的全部工具 |
| `/chats` · `/switch 序号` · `/new` | 保存的对话（和网页共用） · 打开一个 · 重新开始 |
| `/workspace 路径` | 换工作的文件夹（`/workspace off` 不用文件夹） |
| `/context` · `/status` | 上下文用了多少 · 本次会话用量 |
| `/good` · `/bad` | 评价上一个回答，会影响以后自动选哪个模型 |
| `/help` · `/exit` | 全部命令 · 退出 |

## 实测数据

都是真实运行，两边用同一个模型、同一批任务：

| 任务集 | TAW | 普通 LangGraph | 解决了几个 |
| --- | --- | --- | --- |
| 14 个日常工作区任务（DeepSeek，2026-11-13；每个任务的平均值） | 8 秒，7.6k 输入 Token | 17 秒，154k | 两边全部解决 |
| 一个小型 Python 服务上的 5 个任务：修 bug、加功能、跨文件改名、在 8000 行日志里找原因、列出所有路由（平均值） | 17 秒，41k | 20 秒，486k | 全部，用隐藏测试判定 |
| SWE-bench Verified Mini 里的 25 个 django 任务（DeepSeek，2026-11-19；两边都不许运行代码；按官方规则在本地评分） | 66 秒，211k，约 1.5 美分 | 62 秒，238k，约 1.5 美分 | **22** 比 21 |

<details>
<summary>这些数字说明了什么，没说明什么</summary>

- 省下的 Token 来自 TAW 不往上下文里塞的东西：写文件、记笔记、技能、命令这些工具，只有请求真的需要那类操作时才提供。很大的工具结果会先存到一边，需要时再分页读回。旧结果只有在上下文快满时才折叠。CSV/TSV 文件有精确的 `aggregate_table` 工具，模型不用靠"读一遍再数"。
- 如果把所有文件读一遍本来就很便宜，比如在很小的项目里修个 bug，普通 LangGraph 反而更省：大约只用 TAW 的一半。
- 在大型代码库上，节省基本消失：那里的大部分输入两边都能命中缓存。
- 让 TAW 跑现有测试，或者先写一个复现问题的测试，在三轮 SWE-bench 里并没有多解决任务（只读：75 次里 65 次解决；先复现：75 次里 67 次；2026-12-05），耗时却多了约 3 倍。
- 通义千问（`qwen-plus`，2026-11-30）：`taw probe` 五项检查全部通过，重复请求有 97% 的输入命中缓存；在小项目上，5 个修改任务里有 4 个在 4–16 秒内给出了正确的 diff。第 5 个找到了原因，但只描述了怎么修。想让它直接改，就说"修掉它"并加上 `--mode work`。
- 工作区搜索会先按关键词立刻给结果，向量索引在后台建。在一个 1442 个文件的项目上，第一次搜索约 5 秒建好索引，之后每次约 50 毫秒。

</details>

### 和其他开源 Agent 比

同一个模型、同样 17 个 SWE-bench Verified Mini 的 django 任务，按官方规则在本地评分。
TAW 和普通 LangGraph 只能读代码；mini-swe-agent、Hermes 和 pi 还能用命令行。

| 模型、日期 | TAW | 普通 LangGraph | [Hermes Agent](https://github.com/NousResearch/hermes-agent) 1.0 | [pi](https://github.com/earendil-works/pi) | [mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent) |
| --- | --- | --- | --- | --- | --- |
| DeepSeek flash，2026-12-09：解决数、每题平均花费 | **16/17**，1.46 美分 | 16/17，1.63 美分 | 没跑 | 没跑 | 14/17，1.75 美分 |
| 通义千问 `qwen-plus`：解决数（TAW 0.2.1 为 2026-12-24，其他为 2026-12-10） | 9/17 | **12/17** | **12/17** | **12/17** | 没跑 |
| …… 每题平均花费 | 0.053 元 | **0.052 元** | 0.128 元 | 0.054 元 | |
| …… 每解决一题的花费 | 0.101 元 | **0.074 元** | 0.182 元 | 0.076 元 | |
| …… 命中缓存的输入占比 | **94.0%** | 53.3% | 37.4% | 63.8% | |

<details>
<summary>这次对比说明了什么，没说明什么</summary>

- 用 `qwen-plus` 时 TAW 解决得仍然最少。2026-12-10 只解决 4 题：17 题里有 9 题，模型只描述了怎么修，没有提出修改，TAW 也把这当成完成。
  现在 TAW 会把这种回答退回一次（0.2.0 起），2026-12-24 重跑解决了 9 题。没解决的 8 题里，2 题仍然没改文件（其中 1 题到了 100 次调用上限），6 题改错了，其中 1 题留下了语法错误。
- 这个修复是看着那 9 题的失败做的，换成没见过的题，成绩可能低于 9/17。有 2 题 2026-12-10 解决了，2026-12-24 反而没解决。
  每组只跑一轮，进步和剩下的差距在统计上都不显著。
- 用通义千问时，TAW 没命中缓存的输入最少，比其他几家少 52–82%，因为它会标记百炼的显式缓存。
  但它调用模型的次数更多（中位数 18 次，其他几家 7–10 次），总输入也最多，所以每题花费和普通 LangGraph、pi 差不多。2026-12-10 每题是 0.037 元，当时很多题没改文件就提前结束了。
- Hermes 和 pi 运行时可以随意联网、读写文件。17 题里两家都没有联网。
- 局限：17 题都来自同一个代码库，每个 Agent 只跑一轮，只用了两个模型；通义千问那几行里，TAW 和其他几家相隔两周。Hermes 是通用助手，不是专门写代码的 Agent。Hermes 和 pi 没用 DeepSeek 跑过。

</details>

## 工作原理

```mermaid
flowchart LR
  subgraph you["你"]
    T["终端：taw"]
    P["taw -p / 任务接口"]
    W["网页：taw-api"]
  end
  subgraph loop["一个任务（LangGraph 循环，可续跑）"]
    M["调用模型"] --> TL["工具：读、搜、统计、跑测试"]
    TL --> A{"要改东西或调用外部系统？"}
    A -- "是：等你决定" --> AP["批准 / 拒绝"]
    A -- 否 --> C
    AP --> C["上下文：快满时才折叠旧结果"]
    C --> M
    M -- "答案" --> K["检查：引用、必需的输出"]
    K -- "不对：再来一次" --> M
  end
  you --> loop
  K --> D["答案 + 引用"]
  loop <--> S[("~/.taw：SQLite 事件、检查点、提议、审计")]
  M <--> R["模型路由：DeepSeek、Anthropic、OpenAI 兼容、Ollama…"]
```

三个核心设计：

1. **规则和框架分开。** `domain/` 里放任务约定、预算、审批策略和引用检查，不依赖任何框架或厂商 SDK。LangGraph 只负责跑循环和保存检查点。
2. **每个副作用都是提议。** 写文件、可能改东西的 MCP 调用、一条记忆、一个新技能，都要先提议。模型不能批准自己的提议。
3. **每个事件都会保存。** 所以任务能续跑、能审计，也能打包成"胶囊"（capsule），换个模型重新跑。

`src/taw/` 里各文件夹管什么：

| 文件夹 | 里面是什么 |
| --- | --- |
| `domain/` | 规则：任务约定、预算、审批策略、引用和输出检查 |
| `harness/` | LangGraph 循环，每一步一个文件：调用模型、工具、审批、检查、上下文 |
| `adapters/` | 所有对外的部分：模型协议（OpenAI 兼容、Anthropic）、SQLite 存储、服务商档案、沙箱、测试运行器、搜索索引 |
| `tools/` | 模型能调用的工具，以及每个工具什么时候提供 |
| `actions/` | 文件改动：提议、批准、应用、回读、撤销 |
| `models/` | 模型注册表、多模型之间的路由、`taw probe` |
| `retrieval/`、`memory/`、`skills/` | 工作区搜索；批准过的笔记；技能包和 `SKILL.md` |
| `orchestration/`、`capsules/`、`enterprise/` | 多智能体运行；打包的任务；团队角色、策略和审计 |
| `web/` | 网页服务端；它的 Vue 源码在仓库顶层的 `web/` |
| `cli*.py`、`chat*.py`、`api.py` | `taw` 命令、终端对话和 `taw-api` |

## 使用指南

点开感兴趣的主题。

<details>
<summary><b>改动、审批和 MCP</b></summary>

智能体只能通过你批准的提议来改文件。它先给你看 diff，由你决定。写入后会回读确认，也可以撤销（终端里用 `/actions`、`/rollback`；网页上是"文件操作"页；`taw -p --autonomy propose` 的任务用 `taw action ...`）。

MCP 服务从 `~/.taw/mcp.json` 读取（`{"servers": {"名字": {"command": ..., "args": [...]}}}`）。
没有标记 `"read_only": true` 的服务可能会改动别的系统。所以只读任务不会拿到它的工具，而且对它的每次调用都要像改文件一样等你批准：你会看到确切的参数，批准后只执行一次，并且无法撤销。

</details>

<details>
<summary><b>记忆、技能和项目规则</b></summary>

**记忆。** 智能体可以建议记一条笔记，你同意后才生效（`/memory`、`/remember`、`/forget`；网页"记忆"页；`taw memory ...`）。

**技能和规则。** 每个任务开始时只带上和请求相关的少数几个技能：5 个内置技能包、你批准过的技能，以及工作区里的 `SKILL.md`（`.agent/skills/<名字>/SKILL.md`）。`AGENT.md`、`AGENTS.md` 和 `.agent/rules/*.md` 在该工作区的每个任务里都会遵守。新技能在你批准之前都只是提议，撤销一次修订会恢复上一版（`/skills`、`/instructions`、`/work`、`/research`、`/docs`；网页"技能"页；`taw -p --skills --mode work`）。

</details>

<details>
<summary><b>答案核对</b></summary>

任务结束前，答案会被检查：必须包含的文字、长度或 JSON 字段（`taw -p --expect ... --min-chars ... --json-keys a,b`；`POST /tasks` 里的 `"output_checks"`），以及每个 `路径:起始行-结束行` 引用是否和文件、和任务读过的内容一致。检查不通过会退回模型重答一次。终端、网页和 `taw -p` 默认开启（`taw -p` 可用 `--no-check-citations` 关闭）；任务接口要传 `"check_citations": true`。

引用了对话中从没打开过的文件，算作不通过：模型必须去读这个文件再重答，所以对文件内容的猜测不会被当成事实交给你。引用了打开过的文件里没读过的行，只会记一笔，因为之前的对话轮次可能已经看过。

![完成的答案：它引用的每个 路径:行号 都对照文件检查过，下方还有这次运行的模型调用次数、Token 和缓存命中情况。](media/answer.png)

</details>

<details>
<summary><b>助手：几个智能体一起看一个问题</b></summary>

一个问题里有互不相干的几块（比如"审批、记忆、选模型各是怎么运作的？"），可以分给最多 3 个助手。每个助手都是一个独立的任务，上下文是全新的；主智能体看它们的简短报告，再写出最终答案。最终答案里的引用照常核对。

| 设置 | 会怎样 |
|---|---|
| **自动**（对话和网页默认） | 由模型决定。它被告知：只有两三块内容各自要读好几个文件时才派 |
| **开** | 每个问题都派；没派就作答的，会退回给模型一次 |
| **关** | 一个智能体自己做完（`taw -p` 和任务接口默认，脚本花费和以前一样） |

在网页输入框的"助手"菜单、终端的 `/agents auto|on|off`（默认值用 `TAW_HELPERS` 设）、`taw -p --helpers auto`，或 `POST /tasks` 的 `"helpers"` 里设置。`TAW_MULTI_AGENT_ENABLED=false` 对所有人关掉助手。

助手只能读：不能提议改文件、不能记东西，也不能再派助手。一个任务最多给它们 30 万 Token、派 3 轮。停止任务（停止按钮、Ctrl+C）时，助手一起停。

**派助手并不更快，也不更省。** 拿本仓库的一道三方面安全题实测（qwen3.6-plus，每种只跑一次）：一个智能体用了 66 秒，未命中缓存的输入加输出约 3 万 Token；派助手用了 124～138 秒，约 9.1 万～12.9 万 Token。换来的是每一块读得更细，主智能体的上下文更小。

![一次真实运行，助手设为"自动"：模型把问题分成三块，一个助手已做完，另外两个还在读。](media/helpers.png)

</details>

<details>
<summary><b>运行你的测试</b></summary>

想让智能体在工作时跑你项目的测试，就在 `TAW_TEST_COMMAND` 里设好命令（比如 `PYTHONPATH=. /path/to/venv/bin/python -m pytest -q`），再给它一个运行环境：在 `TAW_TEST_OCI_IMAGE` 里填一个按 digest 固定的镜像（Docker 或 Podman），或者在 macOS 上设 `TAW_ALLOW_DEPRECATED_SANDBOX_EXEC=1`。

之后 `run_tests` 工具会在工作区的一份临时副本上运行模型指定的测试：没有网络，也读不到你的密钥。命令永远是你设的，不会用仓库里自带的。模型还可以往这份副本里加最多 3 个新测试文件（`scratch_files`），用来在修 bug 前先复现它；这些文件永远不会进入你的工作区。用 colima 时，工作区要放在你的用户主目录下，那是虚拟机唯一能看到的地方。

</details>

<details>
<summary><b>模型和服务商</b></summary>

哪些服务商真实跑过（2026-11-30）。TAW 支持 OpenAI 兼容协议和 Anthropic 原生协议，所以理论上任何支持其中之一的服务商都能用；但只有标注"已测试"的真正跑过：

| 服务商 | 状态 |
| --- | --- |
| DeepSeek | 已测试：完整的真实模型测试集、上面的基准测试、probe 5/5 |
| 通义千问（阿里云百炼） | 已测试：probe 5/5、真实修改任务、完整的真实模型测试集（依赖 DeepSeek 专有接口的测试跳过） |
| Ollama（本地） | 在 8 GB 内存的 M1 上测过：能连上、能调用工具；小模型改代码会出错（见"本地模型"） |
| OpenAI、Anthropic、Kimi、GLM、硅基流动、OpenRouter、LM Studio | 只有预设，还没真实跑过。已知的差异（缓存 Token 和思考过程在哪里返回）已经处理，并有离线测试覆盖 |

有些模型会把工具调用写成普通的 JSON 文本，而不是真正的调用；如果整条回复就是这个调用、并且这个工具确实提供了，TAW 会把它当作调用处理。

**多个模型。** 在 `TAW_MODELS` 里列出它们，每个任务会被分配给其中一个：先看硬性要求，再看规则打分，某个模型在某类任务上跑满 5 次后再参考实测结果（`/model`、`/good`、`/bad`；`taw models`）。如果把 `TAW_ESCALATION_MODEL` 设成其中一个，任务仍从较便宜的默认模型开始，只有答案检查失败后的重试才换到更强的模型。

**`taw probe [模型…]`。** 用新接口之前先跑一下，尤其是中转站。它对每个模型发几次小的真实请求（约 1 万输入 Token），检查模型能否回答、是否返回 Token 用量、能否用正确参数调用工具、能否读懂工具结果、能否命中提示缓存。它还会指出和模型不匹配的设置：Claude 模型走 OpenAI 兼容协议会丢失缓存；通过中转站给 DeepSeek 发 PDF 会被拒绝。有检查失败时退出码为 1。

**服务商档案。** 多个服务商可以同时保存在 `~/.taw/providers/` 里（只有你自己能读，包括密钥）：

- `taw provider add [名字]` 输入密钥时不回显，其余的自己判断：密钥是哪家的、接口地址、以及从这把密钥能调用的模型里挑一个默认模型（也可以用 `--base-url … --model …` 自己指定）。然后问你要不要马上切换到这个档案（脚本里用 `--use` 或 `--no-use` 决定）。不写名字时用厂商名（`dashscope`、`deepseek`……，重名会加编号）；
- `taw provider detect` 只判断密钥是哪家的，不保存（加 `--check` 会确认并列出可用模型）；
- `taw provider save 名字` 把当前生效的设置存成档案；
- `taw provider use 名字`（终端对话里是 `/provider use`，网页上是"设置 → 模型服务"页）立即切换。

怎么认出密钥：OpenAI（`sk-proj-`…）、Anthropic（`sk-ant-`）和 OpenRouter（`sk-or-v1-`）的密钥自带厂商标记，只会去问这一家要模型列表。DeepSeek、百炼、Kimi、智谱、硅基流动的密钥长得很像，所以 TAW 会列出它打算询问的官方地址（用它们免费的 `GET /models`，不消耗 Token，遇到第一个接受这把密钥的就停），等你同意后再问；终端里确认，或在网页上点"同意并核对"。密钥不会发到别处，也不会再显示出来。如果从密钥格式看不出厂商，`taw provider add` 会给出编号列表，只询问你选的那一家。指定了 `--base-url` 时，会先问这个地址要模型列表，被拒的密钥不会保存。每次询问 5 分钟没回应就放弃，什么都不保存。

各厂商自己的请求规则都按官方文档处理：OpenAI 用 `max_completion_tokens`（它的推理模型不接受 `max_tokens`）；`TAW_THINKING=on|off` 可以开关思考模式，适用于 DeepSeek、智谱和 Kimi（`thinking.type`）、百炼和硅基流动（`enable_thinking`）以及 OpenRouter（`reasoning.enabled`）；留空则每个模型保持默认。百炼、Kimi、智谱和硅基流动的国内站和国际站地址不同，密钥也各自独立，两种都有预设。

生效中的档案是自成一体的：这时 `config.env` 不再提供任何服务商设置，上一个服务商的设置不会带过来。`taw -p … --provider 名字` 和 `taw probe --provider 名字` 只在这一次运行中使用指定档案。

在网页的"设置 → 模型服务"页上，每个档案是一张卡片，正在用的排第一。卡片上显示谁能看到经它发出的请求（模型厂商本身、第三方，还是这台电脑）、最近一次检查结果，以及过去 30 天的调用次数、Token、缓存命中和最近一次失败。"添加服务商"可以从预设开始，也可以填自定义的中转站；表单在保存前会预览档案，密钥只能写不能读。编辑时会保留已存的密钥，但改了地址的档案需要重新填密钥。卡片上的检查按钮会用档案的默认模型跑一遍 `taw probe` 的检查。每次切换都记在 `~/.taw/providers/history.jsonl` 里，密钥从不记录。正在使用的档案不能删除。

**Claude** 模型走 Anthropic 原生协议：安装可选 SDK（`uv sync --extra anthropic`）并设置 `TAW_MODEL_PROTOCOL=anthropic-native`。同一个任务内思考块会原样传回，`TAW_ANTHROPIC_CACHE_TTL=1h` 可让提示缓存保留一小时。

</details>

<details>
<summary><b>本地模型（Ollama、LM Studio）</b></summary>

Ollama 和 LM Studio 不需要密钥：`taw provider add ollama --protocol ollama --base-url http://127.0.0.1:11434/v1 --model qwen2.5:3b`（提示输入密钥时直接回车，再回车一次切换过去）。本地模型可能要几分钟才吐出第一个字，所以 TAW 最多等 10 分钟（云端接口是 120 秒）。

在 8 GB 内存的 Apple M1 上实测（2026-11-30），让你对小模型有个预期：

- `qwen3:4b`：`taw probe` 的连接、Token 用量、工具调用、工具结果都通过了，缓存检查超时。它每次回答前都要思考，每秒只出 2–5 个 Token，一次任务调用超过了 10 分钟。
- `qwen2.5:3b`（不思考）：模型加载后，每个任务 4–17 秒，同一个单行修改跑了 4 次，一次都没改对。两次给出了错误的 diff（一次改了变量名，一次漏了 `#`），都停在审批环节被拒绝，文件从未被改动。一次要求提供更多上下文。还有一次（在本版本修复之前）声称做了一个它根本没提议过的修改。

小型本地模型适合私下阅读和搜索你的文件。要改东西，请用更强的模型，并在批准前看清 diff。

</details>

<details>
<summary><b>附件和流式输出</b></summary>

可以给问题附上文本文件或图片（网页上的回形针、终端里的 `/attach`、`taw -p --attach 文件`）。图片只发给 `TAW_MODELS_WITH_IMAGES` 里列出的模型，PDF 只发给 `TAW_MODELS_WITH_DOCUMENTS` 里列出的模型。DeepSeek 只接受以引用方式提供的 PDF，所以每个 PDF 会上传到它的 Files API 一次并按 id 引用，TAW 退出时删除这些上传（`TAW_PDF_UPLOAD=on|off|auto`；`auto` 只对 DeepSeek 这样做）。

答案会边生成边显示在终端和网页上；`TAW_STREAM=off` 可以关掉。

</details>

<details>
<summary><b>长任务：休眠、网络和余额用完</b></summary>

- **任务运行期间电脑不会休眠。** TAW 只在任务运行期间阻止空闲休眠（macOS 上用 `caffeinate -i`，Linux 上用 `systemd-inhibit`，Windows 上用 `SetThreadExecutionState`）；屏幕仍可能关闭。`taw doctor` 显示是否开启；`TAW_KEEP_AWAKE=off` 可关闭。
- **合上盖子会暂停任务，不会终止。** 用电池时，macOS 合盖就会休眠，不管应用怎么要求。电脑醒来后，任务从原处继续。2026-12-01 实测：一个通义千问上的任务在合盖后又跑了约 28 秒，休眠 2 分 37 秒，开盖后 50 秒完成，没有重试，什么也没丢。
- **被网络打断的模型调用会重试**，间隔 2、5、15、30 秒。密钥被拒或调用超时不重试。每次重试都记为 `model.retrying`。
- **原地打转的任务会被叫停。** 一个任务最多调用模型 100 次（大多数约 10 次就完成，解决的 SWE-bench 题里最长的用了 61 次）。第 100 次调用会要求模型拿已有的发现直接作答，并说明哪些没做完；到这时仍没有答案的任务记为超出预算，保留模型最后说的话。`TAW_MAX_MODEL_CALLS=250` 可以放宽，`off` 取消限制。
- **服务商余额用完，任务会交给另一个已保存的档案。** 当服务商返回余额或配额用完（HTTP 402，或它自己的说法，比如 "Insufficient Balance"、"insufficient_quota"、"Arrearage"、"余额不足"），同一个调用会转到 `~/.taw/providers/` 里另一个有密钥的档案的默认模型，接下来 30 分钟内的新任务也从那里开始。本地档案不参与切换。网页和终端都会提示（比如"deepseek 余额不足，已切换到 qwen…"），切换记为 `model.switched`。`TAW_PROVIDER_FALLBACK=off` 会让任务直接失败。
- **出错时会告诉你怎么办。** 密钥被拒、服务商没有这个模型、请求不被接受（比如把图片发给看不了图的模型）、网络断开、服务商繁忙，错误下面都有对应的建议。
- **同一个任务同时只在一个进程里跑。** 终端和网页共用 `~/.taw`。在一边运行的任务，在另一边显示为运行中，在那边续跑会被拒绝，而不会跑两遍。

</details>

<details>
<summary><b>网页及其设置</b></summary>

`TAW_WORKSPACES=/path/a:/path/b uv run taw-api` 会在 `http://127.0.0.1:8000/` 提供网页和任务接口。MCP 服务和模型设置可以在网页上改（"MCP 服务"、"设置 → 模型服务"页），会写入 `~/.taw/mcp.json` 和 `~/.taw/provider.env`（从不写入存密钥的 `~/.taw/config.env`），无需重启即生效；`TAW_WEB_CONFIG=off` 可关闭网页改设置。不在本机回环地址上监听时，`taw-api` 要求设置 `TAW_API_TOKEN`，网页会要求输入它。容器镜像运行的是任务接口，见 [`Dockerfile`](Dockerfile) 开头的说明。

</details>

<details>
<summary><b>界面语言</b></summary>

终端里，`taw lang zh`（对话里是 `/lang zh`）切换语言并记在 `~/.taw/ui.json`；任何命令加 `--lang en` 只对这一次生效，`TAW_LANG=en|zh` 优先于保存的选择。都没设时跟随系统语言（`LANG`）：`zh_*` 用中文，其他用英文。网页在侧边栏底部有自己的语言选择：保存在浏览器里，第一次访问时跟随浏览器语言，并让服务端用同样的语言回应这个页面。模型回答用什么语言是另一回事：它跟随每个问题的语言。

</details>

<details>
<summary><b>全部命令</b></summary>

大部分终端对话命令也能直接在 shell 里运行。`taw --help` 会全部列出：

```text
对话        taw · taw -c（继续最近的对话）· taw -p 问题 · taw --resume 任务
设置        taw init · taw doctor · taw probe [模型…] · taw config [show] · taw serve
            taw version · taw lang [en|zh]
任务        taw task list | show | run | resume · taw ask 问题… · taw artifact show
            taw capsule pack 任务 [路径] | verify 路径 | rerun 模型 路径
文件改动    taw action list | show | approve | reject | rollback ID
模型和工具  taw models · taw tools · taw provider list | add | detect | save | use | show | remove
            taw mcp status | add | add-readonly | remove
记忆        taw memory list | add | approve | reject | forget
技能        taw skills list | yes | no | undo | on | off · taw packs · taw instructions · taw files
受控执行    taw executor · taw shell run · taw browser check URL · taw agents run "A | B"
            taw media inspect 文件
企业        taw enterprise status | decide | token | audit export | audit verify
```

</details>

<details>
<summary><b>团队和组织</b></summary>

团队使用时，在 `~/.taw` 里放一个 `enterprise.json`。没有这个文件，一切照旧。有了它：

- 每个人有自己的令牌和角色；任务、工具调用、审批、多智能体运行和设置修改，每次都会按角色和组织策略检查，每个决定都有记录（`taw enterprise status | decide | token`）；
- `taw enterprise audit export /绝对路径.jsonl` 会把任务、审批、浏览器和多智能体运行以及权限决定追加到一个只有你能读、按哈希串成链的 JSON Lines 文件里（只记 id、哈希和状态，从不记问题原文、文件内容或工具输出）；`taw enterprise audit verify` 校验这条链；
- 成员可以属于团队（`"teams": ["finance"]`）：`taw memory add --team finance`（或记忆页）可以共享一条带分级的笔记，在确切文本被批准后，只有这个团队能看到和调用。个人笔记按人保存：只有写的人能看、能决定、能调用；
- 行业包为某个行业加上经过检查的技能：`taw enterprise pack new kyc --industry banking > kyc.json` 生成一个已签封的起步模板，`pack check kyc.json --seal` 离线检查，`pack add` 在这个人有 `pack:register` 权限、且策略的 `allowed_industries` 里有这个行业时完成注册。

</details>

## 参与贡献

欢迎提 Issue 和 Pull Request。搭开发环境：

```bash
uv sync --all-extras                       # 装上 CI 做类型检查时用到的全部依赖
uv run pytest tests_public                 # 离线：用脚本化的假模型，不需要密钥和网络，几秒跑完
```

提 Pull Request 之前，先跑一遍 CI 会跑的检查：

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy && uv run python scripts/check_size.py && uv run pytest tests_public
```

项目规矩：

- **文件保持小巧。** 每个文件最多 300 行，每个函数最多 50 行；CI 用 `scripts/check_size.py` 检查。按职责拆分（`x.py` + `x_support.py`），不要拆成互相回调的碎片。
- **规则不依赖框架。** `domain/` 不引入 LangGraph、模型 SDK 或 Web 框架（只用 Pydantic）。
- **每条安全规则都有离线测试。** `tests_public/` 用脚本化的模型驱动真实的运行时：审批、工作区边界、不可信文本的隔离、预算、审计链、API 令牌。改动其中任何一条规则，都要附上一个没有这个改动就会失败的测试。
- **每条面向用户的文字都是双语的**，写成 `t("English", "中文")`（`taw/i18n.py`；网页是 `web/src/i18n.ts`）。发给模型的提示词保持英文。

网页是 `web/` 里的 Vue 3 + Vite + TypeScript 应用。构建产物提交在 `src/taw/web/static/` 下，所以运行 TAW 不需要 Node。要改网页：`cd web && npm ci && npm run build`（`npm run dev` 会启动开发服务器，API 请求转发到 8000 端口的 `taw-api`），然后提交重新构建的文件；构建产物过期的话 CI 会失败。

## 安全

TAW 让模型操作你的文件，所以审批、工作区边界或沙箱规则上的漏洞都属于安全问题。请通过 [GitHub 私密漏洞报告](https://github.com/JackZeng1057/trustworthy-agent-workspace/security/advisories/new) 私下报告，不要发公开 Issue。其他 bug 和想法欢迎提 [Issue](https://github.com/JackZeng1057/trustworthy-agent-workspace/issues)。

## 许可证与历史

Apache-2.0。这个 Python 实现（原名 TAW-Py）在 2026-11-13 取代了 TypeScript 版的 TAW 1.0；TypeScript 版没有公开发布。设置项都以 `TAW_*` 命名（旧的 `TAW_PY_*` 名字仍可用），数据存放在 `~/.taw`。
