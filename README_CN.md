# Reincarnate（转生）

[English](./README.md) | 简体中文

> **回退掉中间噪音，只把验证过的真相带回过去——零复制粘贴、零临时文件。**

**Reincarnate** 是一个面向 AI 编程助手的上下文治理插件（Skill + 生命周期 Hook）。当多轮头脑风暴、走弯路排查或大量无关代码阅读让上下文窗口不断膨胀时，Reincarnate 会在你准备从“讨论”转入“写代码”前主动暂停，精准定位最干净的历史回退节点（或直接把编码委派给干净的子 Agent），并由**未来态的自己**把验证过的方案交给**过去态的自己**。

利用 Antigravity CLI 在回退后对 `transcript.jsonl` / `transcript_full.jsonl` 采用只追加（append-only）的特性，**v2.0 实现了彻底的零复制粘贴自动载入**：回退到目标节点后只需输入 **`/reincarnate`**，插件就会直接从刚放弃的未来分支里无损捞出完整交接并自动注入，无需手动复制粘贴，也不向磁盘写任何额外临时文件。

---

## 支持平台

| 平台 | 目录 | 状态 |
| :--- | :--- | :--- |
| **Antigravity CLI（`agy` / Gemini）** | [`antigravity/`](./antigravity/) | 已支持（`v2.0.0`） |
| **Claude Code** | `claude-code/` | 规划中 |

---

## 为什么需要 Reincarnate？

在真实开发对话里，我们经常会和 Agent 聊十几轮需求、读一堆排查文件、推翻两三个备选方案，最后才敲定真正的实现路径。等你说“好，开始写代码吧”的时候，上下文窗口往往已经塞满了一半的无效讨论与过期代码片段。

Reincarnate 通过一套**未来态 → 过去态**闭环工作流解决这个问题：

```text
多轮讨论与探索（上下文跨过 35% 或 200k 绝对上限）
        │
        ▼
PreInvocation Hook 在每轮首步注入 1 行轻量水位事实
（仅在存在高收益回退点时注入；纯问答/讨论阶段保持静默）
        │
        ▼
转入写代码时：Agent 暂停并给出 4 选 1 菜单
  1. 回退并自动载入交接（推荐）
  2. 交给干净的子 Agent 实现（无需回退当前对话）
  3. 用 /compact <focus> 有损压缩
  4. 直接在当前上下文写代码
        │  （也可随时手动输入 /reincarnate 直接生成交接）
        ▼
单条消息输出：回退指引（Turn #K + 双击 Esc vs /rewind）+ ```reincarnate 交接块
        │
        ▼
回退到 Turn #K → 直接输入 /reincarnate（无需复制粘贴！）
        │
        ▼
Hook 从 transcript_full.jsonl 刚放弃的分支无损恢复交接
→ 过去态的自己核对目标文件后直接满血开工！
```

---

## 核心功能（Antigravity CLI / Gemini v2.0）

### 1. 零复制粘贴自动载入（基于只追加日志分支恢复）
- Antigravity CLI 在回退时不会截断 `transcript.jsonl`，而是将 `step_index` 回拨并追加新分支。
- Reincarnate 按 `step_index` 回退精确切分出**当前活跃分支**与**被放弃分支**，并直接从同目录的 `transcript_full.jsonl` 读取未截断的交接全文。
- 回退到 Turn `#K` 后只需输入 **`/reincarnate`**，`PreInvocation` Hook（以及 `reincarnate.py` 兜底）会自动注入完整交接并写入 `[reincarnate-landed id=...]` 防重标记——彻底告别“忘先 `/copy` 就回退导致内容丢失”的风险，且**不写任何临时文件**。
- 同时保留 ```` ```reincarnate ```` 代码块手动复制粘贴作为兜底（协议头支持前几行宽松匹配）。

### 2. 每轮轻量实时水位事实（告别僵硬档位状态机）
- 取消固定档位状态机，改为仅在满足以下全部条件时，于新用户轮次的**第一步**注入一行简洁客观的水位事实：
  1. 当前占用跨过有效阈值（默认 **`35%` 或 `200k` tokens 绝对上限，取较小者**——让 1M 窗口模型在 200k 时即可感知，而不必等到 524k）；**且**
  2. 存在能释放 `≥ max(30k, 当前上下文 25%)` 的活跃候选轮次（**包含当前轮**，适配单轮内长探索场景）。
- **O(1) 尾读快筛**：先只读 `transcript.jsonl` 尾部，未达阈值时即使 10 MB+ 日志也在 ~20ms 内直接返回。
- **双模型保守窗口**：当 Orchestrator 交替调用不同窗口模型（如 512K Neon + 1M Carbon）时，取活跃模型最小窗口计算占比，避免百分比来回震荡。
- **自动排除子 Agent**：严格过滤 `source == "USER_EXPLICIT"`，不打扰内部或子 Agent 会话。

### 3. 活跃分支与工作区分析器（`reincarnate.py`）
- 只统计当前活跃分支，彻底隔离历史被放弃分支的轮次、token 增量与编辑记录。
- 同时追踪文件编辑工具（`edit_file`、`write_file` 等）与 `run_command` shell 命令，并结合 `git status --short` 和 `git diff --stat` 给出准确回退建议：
  - **空输入框双击 `Esc`**（v1.5.19+）：**纯聊天回退，不动磁盘文件**——适用于目标节点后没改文件，或希望保留有效改动。
  - **`/rewind`（别名 `/undo`）**：**回退对话并回滚工具修改的文件**——适用于丢弃目标节点后的试错代码。
  - 若目标节点后执行过 `run_command`，显式警示 **shell 命令造成的文件改动不会被双击 `Esc` 或 `/rewind` 自动撤销**，提示结合 `git` 检查。

### 4. 四选一交互与升级版交接模板
- 主动提醒时提供 4 个选项：**回退并自动载入交接** / **交给子 Agent 在干净上下文实现** / **`/compact` 定向压缩** / **直接开写**。
- 手动执行 `/reincarnate` 时跳过多余确认，**单条回复**直接给出回退指引与 ```` ```reincarnate ```` 交接块。
- 交接模板完整涵盖：**第 K 轮原始需求**、**用户原话逐字引用**、**最终方案**、**已排除方向与避坑约束**、**未决问题**、**已核实的环境事实**、**关键代码索引**（明确要求编辑前先读文件核实当前行号，不盲信旧行号）与 **当前工作区状态**。

### 5. 零依赖 & 兼容 Python 3.9+
- 仅使用 Python 标准库，macOS / Linux 开箱即用（兼容 macOS 自带 Python 3.9.6）。

---

## 安装方法（Antigravity CLI / Gemini）

### 前置条件
- 已安装 [Antigravity CLI（`agy`）](https://antigravity.google)
- Python 3.9+（`python3`）

### 方式一：使用 `agy plugin install` 安装（推荐）

临时克隆仓库并安装 `antigravity/` 插件包，CLI 会自动将其安装到 `~/.gemini/config/plugins/reincarnate`：

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
agy plugin install /tmp/reincarnate/antigravity
rm -rf /tmp/reincarnate
```

### 方式二：手动全局安装

直接将 `antigravity/` 目录复制到 Antigravity 全局插件目录：

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
mkdir -p ~/.gemini/config/plugins
cp -R /tmp/reincarnate/antigravity ~/.gemini/config/plugins/reincarnate
rm -rf /tmp/reincarnate
```

### 方式三：项目级 / 工作区安装（适合团队共享）

复制到目标项目的 `.agents/plugins/` 下并提交到仓库，团队成员拉取后即可自动生效：

```bash
git clone https://github.com/DevriesL/reincarnate.git /tmp/reincarnate
mkdir -p .agents/plugins
cp -R /tmp/reincarnate/antigravity .agents/plugins/reincarnate
rm -rf /tmp/reincarnate
```

### 验证安装

执行：

```bash
agy plugin list --json
```

看到 `reincarnate`（`2.0.0`）为启用状态，且包含 `reincarnate` skill 与 `reincarnate-context-guard` hook 即表示安装成功：

```json
{
  "name": "reincarnate",
  "enabled": true,
  "version": "2.0.0",
  "skills": ["reincarnate"],
  "hooks": ["reincarnate-context-guard"]
}
```

### 更新、启停与卸载

- **更新**：重新执行“方式一”的命令即可（`agy plugin install` 会自动覆盖旧版本）。
- **临时禁用 / 重新启用**：
  ```bash
  agy plugin disable reincarnate
  agy plugin enable reincarnate
  ```
- **卸载**：
  ```bash
  agy plugin uninstall reincarnate
  ```

---

## 使用方式

### 自动触发
正常使用 `agy` 对话即可。纯讨论与问答阶段 Agent 不会打扰你；当上下文占用跨过阈值（默认 `35%` 或 `200k` 上限）且存在高收益回退点、你准备转入写代码时，Agent 会暂停改文件并弹出 4 选 1 菜单（回退并自动载入 / 子 Agent / `/compact` / 直接写）。

### 手动触发
随时在对话中输入以下命令主动评估回退节点：

```text
/reincarnate
```

*（部分版本中也可以通过 `/reincarnate:reincarnate` 调用。）*

### 零复制粘贴回退流程
1. 查看 Agent 给出的诊断报告（推荐回退的 Turn `#K`、预计释放空间、双击 `Esc` vs `/rewind` 建议）以及 ```` ```reincarnate ```` 交接块。
2. 直接执行推荐的回退操作（空输入框**双击 `Esc`** 纯聊天回退，或输入 **`/rewind`** 连同工具修改的文件回滚），选中 Turn `#K`。
3. 在输入框里把 Turn `#K` 的原文替换为 **`/reincarnate`** 并回车——插件会自动从日志中被放弃的分支无损载入交接并立即开工！

*（兜底方式：你依然可以手动复制 ```` ```reincarnate ```` 代码块，在回退后粘贴发送。）*

---

## 自定义配置

可通过编辑 `~/.gemini/config/plugins/reincarnate/config.json` 调整阈值或模型窗口大小：

```json
{
  "threshold_percent": 35,
  "max_tokens_threshold": 200000,
  "min_reclaim_tokens": 30000,
  "min_reclaim_current_percent": 25,
  "default_context_window": 1048576,
  "model_windows": {
    "gemini-4-neon": 524288,
    "orchestrator-(neon)": 524288,
    "gemini-4-carbon": 1048576,
    "gemini-4-hydrogen": 1048576,
    "gemini-4-argon": 1048576,
    "gemini-3": 1048576,
    "gemini-2.5": 1048576,
    "claude": 200000,
    "gpt-oss": 131072
  }
}
```

也支持通过环境变量在当前终端会话中临时覆盖（无需改文件）：

| 环境变量 | 说明 | 示例 |
| :--- | :--- | :--- |
| `REINCARNATE_THRESHOLD` | 覆盖提醒阈值百分比 | `REINCARNATE_THRESHOLD=45` |
| `REINCARNATE_MAX_TOKENS` | 覆盖绝对 token 上限（设为 `0` 关闭上限） | `REINCARNATE_MAX_TOKENS=250000` |
| `REINCARNATE_CONTEXT_WINDOW` | 覆盖上下文窗口大小（token 数） | `REINCARNATE_CONTEXT_WINDOW=524288` |

---

## 仓库目录结构

```text
reincarnate/
├── README.md                                  # 英文主文档
├── README_CN.md                               # 中文文档
├── LICENSE                                    # MIT 开源协议
└── antigravity/                               # Antigravity CLI (Gemini) 插件包 (v2.0)
    ├── README.md                              # 插件内置快速说明
    ├── plugin.json                            # 插件清单
    ├── config.json                            # 阈值与模型窗口配置
    ├── hooks.json                             # PreInvocation Hook 注册
    ├── scripts/
    │   ├── context_guard.py                   # 自动载入 + 轻量水位事实 Hook
    │   └── transcript_lib.py                  # 活跃/放弃分支解析与交接无损恢复库
    └── skills/
        └── reincarnate/
            ├── SKILL.md                       # v2.0 Skill 协议与交接模板
            └── scripts/
                └── reincarnate.py             # 统一活跃分支分析与兜底载入脚本
```

---

## 开源协议

[MIT](./LICENSE)
