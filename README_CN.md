# Reincarnate（转生）

[English](./README.md) | 简体中文

> **回退掉中间噪音，只把验证过的真相带回过去。**

**Reincarnate** 是一个面向 AI 编程助手的上下文治理插件（Skill + 生命周期 Hook）。当多轮头脑风暴、走弯路排查或大量无关代码阅读让上下文窗口不断膨胀时，Reincarnate 会在你准备从“讨论”转入“写代码”前主动暂停，精准定位最干净的历史回退节点，并由**未来态的自己**提炼出一段 100% 纯净、可直接粘贴的编码 Prompt 交给**过去态的自己**。

相比在 60%+ 满是噪音的上下文里硬写代码，或者单纯依赖有损压缩（`/compact`），你可以直接回到分岔之前的干净节点，带上已验证的方案与避坑约束，在清爽的上下文里直接开工。

---

## 支持平台

| 平台 | 目录 | 状态 |
| :--- | :--- | :--- |
| **Antigravity CLI（`agy` / Gemini）** | [`antigravity/`](./antigravity/) | 已支持 |
| **Claude Code** | `claude-code/` | 规划中 |

---

## 为什么需要 Reincarnate？

在真实开发对话里，我们经常会和 Agent 聊十几轮需求、读一堆排查文件、推翻两三个备选方案，最后才敲定真正的实现路径。等你说“好，开始写代码吧”的时候，上下文窗口往往已经塞满了一半的无效讨论与过期代码片段。

Reincarnate 通过一套**未来态 → 过去态**闭环工作流解决这个问题：

```text
多轮讨论与探索（上下文占用跨过 50% 阈值）
        │
        ▼
PreInvocation Hook 自动注入轻量水位提示
（或随时手动输入 /reincarnate 触发）
        │
        ▼
第一步：分析 transcript.jsonl + git status
        → 给出预计释放的 token、建议回退的 Turn #K 与回退方式
        → 通过交互式选项请你确认
        │
        ▼
第二步：确认后仅输出 100% 纯净的 [reincarnate · ...] Prompt
        → 直接输入 /copy 一键复制（零手动框选）
        │
        ▼
回退到 Turn #K（双击 Esc 或 /rewind）→ 粘贴覆盖 → 直接开始写代码
（Hook 与 Skill 自动识别 [reincarnate · ...] 前缀，不二次触发）
```

---

## 核心功能（Antigravity CLI / Gemini）

### 1. 无状态上下文水位监控（`PreInvocation` Hook）
- 直接读取会话的 `transcript.jsonl`（取最新 `PLANNER_RESPONSE` 的 `input_tokens + cache_read_tokens`），**不向磁盘或 `/tmp` 写任何临时状态文件**。
- 内置主流模型上下文窗口映射（Gemini 4 Neon 512K、Gemini 4 Carbon/Hydrogen/Argon 与 Gemini 3 为 1M、Claude 200K 等），支持通过 `config.json` 或环境变量自定义。
- **阶梯式提醒**（默认 `50%`、`65%`、`80%`）：每个档位最多注入一次简洁提醒，绝不刷屏；一旦你回退或执行 `/compact` 使占用降回阈值以下，自动重置。
- **不打扰纯问答**：只在准备从讨论/探索转入实际改代码（`edit_file` / `write_file`）时触发；纯问答与子 Agent 会话自动静默跳过。

### 2. 历史轮次与工作区分析器（`analyze_turns.py`）
- 零参数运行，自动检测当前会话的 `transcript.jsonl` 并检查 `git status`。
- 列出每一轮的进入水位、token 增量、compact 记录以及从该轮起修改过的文件列表，帮你一眼定位最省空间的拐点 Turn `#K`（在 Antigravity CLI 中，回退到 Turn `#K` 会保留 Turn `1..(K-1)`，并把 Turn `#K` 放回输入框等你覆盖）。
- 自动区分并推荐 Antigravity CLI 的两种回退方式：
  - **空输入框双击 `Esc`**（v1.5.19+）：**纯聊天回退，不动磁盘文件**——适用于目标节点后没有改文件，或希望保留已做的有效修改。
  - **`/rewind`（别名 `/undo`）**：**回退对话并尝试回滚工作区文件**——适用于希望顺手丢弃目标节点之后的试错/错误代码。

### 3. 两步分离的纯净 `/copy` 体验
- **第一步**：展示水位诊断（当前占用 → 回退后占用）、推荐回退的 Turn `#K`（时间 + 原文开头预览）与回退方式建议，并弹出选项让你确认。
- **第二步**：你确认后，Agent 的回复里**只包含 100% 纯净的 `[reincarnate · ...]` Prompt**——没有外层代码块、没有前后客套话、没有操作说明——配合 Antigravity CLI 原生 `/copy` 命令即可一键零误差复制，彻底避开手动框选和 macOS 沙箱剪贴板限制。

### 4. 双向协议（未来态 → 过去态）
- 生成的 Prompt 首行固定为 `[reincarnate · 来自后续讨论回退的已验证上下文]`。
- 当你回退并粘贴该 Prompt 后，`context_guard.py` 会直接放行不重复报警，`SKILL.md` 也会指示过去态的自己直接信任已验证的方案、避坑约束和代码索引，跳过重复讨论与无关文件阅读，立刻开始编码。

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

看到 `reincarnate` 为启用状态，且包含 `reincarnate` skill 与 `reincarnate-context-guard` hook 即表示安装成功：

```json
{
  "name": "reincarnate",
  "enabled": true,
  "version": "1.0.0",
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
正常使用 `agy` 对话即可。当上下文占用达到阈值（默认 `50%`）且你要求 Agent 从讨论转入实际写代码时，Agent 会先暂停修改代码，并进入两步回退引导流程。

### 手动触发
随时在对话中输入以下命令主动评估回退节点：

```text
/reincarnate
```

*（部分版本中也可以通过 `/reincarnate:reincarnate` 调用。）*

### 三步丝滑操作流程
1. 查看 **第一步** 的诊断报告（目标 Turn `#K`、可释放 token、推荐 `双击 Esc` 还是 `/rewind`），确认生成纯净 Prompt。
2. 等 **第二步** 输出纯净的 `[reincarnate · ...]` Prompt 后，直接在 CLI 输入 **`/copy`** 一键复制（*务必先 `/copy`，回退后当前屏幕记录会清空*）。
3. 执行对应的回退操作（空输入框**双击 `Esc`** 纯聊天回退，或输入 **`/rewind`** 连同试错文件回滚），选中 Turn `#K` 后 `Cmd+V` / `Ctrl+V` 粘贴覆盖并回车，Agent 会直接基于已验证上下文开工。

---

## 自定义配置

可通过编辑 `~/.gemini/config/plugins/reincarnate/config.json` 调整阈值或模型窗口大小：

```json
{
  "threshold_percent": 50,
  "rewarn_bands": [50, 65, 80],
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
| `REINCARNATE_THRESHOLD` | 覆盖提醒阈值百分比 | `REINCARNATE_THRESHOLD=60` |
| `REINCARNATE_CONTEXT_WINDOW` | 覆盖上下文窗口大小（token 数） | `REINCARNATE_CONTEXT_WINDOW=524288` |

---

## 仓库目录结构

```text
reincarnate/
├── README.md                                  # 英文主文档
├── README_CN.md                               # 中文文档
├── LICENSE                                    # MIT 开源协议
└── antigravity/                               # Antigravity CLI (Gemini) 插件包
    ├── README.md                              # 插件内置快速说明
    ├── plugin.json                            # 插件清单
    ├── config.json                            # 阈值与模型窗口配置
    ├── hooks.json                             # PreInvocation Hook 注册
    ├── scripts/
    │   ├── context_guard.py                   # 无状态水位监控 Hook
    │   └── transcript_lib.py                  # transcript.jsonl 公共解析库
    └── skills/
        └── reincarnate/
            ├── SKILL.md                       # Skill 协议与两步 /copy 流程
            └── scripts/
                └── analyze_turns.py           # 历史轮次与 git 状态分析脚本
```

---

## 开源协议

[MIT](./LICENSE)
