---
name: llm-wiki
description: "操作 Codex-only Markdown 长期记忆：结构化 capture、编译、热路径检索、质量评测、Git 同步、单写者切换和加密备份；历史或项目上下文相关请求也应使用。"
metadata:
  version: "4.0.0"
---

# llm-wiki

人决定什么值得进入长期记忆，Codex 负责捕获、编译、连接、查询和维护知识结构。
只使用 Codex，不维护 Claude、`.claude`、Anthropic API 或其他 provider 入口。

## 唯一活跃架构

```text
公开 llm-wiki 代码仓库
  ├─ runtime / bootstrap / tests / docs
  └─ personal-memory Skill

私有 codex-memory-vault 数据仓库
  ├─ captures/ → 唯一 active compiler → wiki/
  └─ ledger/ + checkpoint + compiler lease

可选 restic 加密快照 → 用户选择的异地存储
```

本机默认路径：

- `~/.codex/memories/`：私有数据仓库，跨电脑 source of truth。
- `~/.codex/llm-wiki/scripts/`：从公开仓库部署的运行时。
- `~/.codex/llm-wiki/inbox/`：指向 `memories/captures/` 的兼容软链接。
- `~/.agents/skills/llm-wiki/` 与 `personal-memory/`：Codex Skills。

## 指令路由

### `wiki init` / 新电脑恢复

先克隆公开代码仓库和私有数据仓库，再运行公开仓库中的：

```bash
python3 scripts/bootstrap.py --mode reader
python3 ~/.codex/llm-wiki/scripts/doctor.py --mode reader --json
```

普通新电脑默认 reader：可以查询和捕获，不得编译。要切换唯一编译机，必须执行
`scripts/failover.py --confirm TAKEOVER --reason "..."`，不能直接改 `compiler.json`。

### `wiki ingest` / “收录进 Wiki”

1. 先读取项目、代码、原文或当前来源，不从旧摘要伪造事实。
2. 应用 `$personal-memory` 的字段化准入；没有明确 `decision_use` 就跳过。
3. 写入 `~/.codex/memories/captures/YYYY-MM-DD-HHMMSS-<slug>.md`。
4. 用 `memory_sync.py publish --path <capture>` 推送这个明确文件。
5. 只把 push 成功称为“已跨电脑同步”；默认等待定时编译。

### `wiki compile`

只有 active compiler 可以执行：

```bash
/bin/zsh ~/.codex/llm-wiki/scripts/run_memory_maintenance.sh
```

读取 job state 与 manifest。对每个未处理 capture 读取相关 Wiki 和必要的当前 source
of truth，明确选择 `skip`、`create` 或 `merge`。先完成 Wiki 编辑，再运行：

```bash
python3 ~/.codex/llm-wiki/scripts/compile.py mark-processed <capture> \
  --decision <skip|create|merge> \
  --summary "<short-summary>" \
  --target-page "<page.md>"
```

`skip` 不传 target；`create/merge` 至少传一个实际存在的目标页。无法安全处理时：

```bash
python3 ~/.codex/llm-wiki/scripts/compile.py isolate <capture> \
  --to <retry|failed> --reason "<reason>"
```

脚本只允许移动当前 job 已选择且尚未处理的 Markdown capture；不得传任意路径。
完成后必须确认 job complete，并把 durable data 推送私库。

### `wiki health`

```bash
python3 ~/.codex/llm-wiki/scripts/health_check.py --dry-run --json
```

这是只读检查。报告 missing link、orphan 和文件名/H1 不一致；不自动制造薄页面。

### `wiki query`

```bash
python3 ~/.codex/llm-wiki/scripts/query.py "<问题>"
```

请求依赖既往偏好、历史决策、已知项目、长期工作流或“之前/继续/还记得”时自动查询；
纯翻译、当前时间、单条命令等自包含请求跳过。优先使用 `--json` 返回的证据块、状态和
刷新提示；只有编辑、冲突或理解完整演化时再读取整页。

Markdown 是唯一持久真相源。本地 SQLite 索引只是可删除、可重建的派生状态。默认排除
`expired` 与 `superseded`，明确询问历史时才使用 `--include-inactive`。Wiki 只能定位
source of truth；可能漂移的事实必须回查当前代码、运行收据或外部当前来源。

### `wiki evaluate`

```bash
python3 ~/.codex/llm-wiki/scripts/evaluate.py \
  --require-suite --require-live-wiki --split tune --json
python3 ~/.codex/llm-wiki/scripts/evaluate.py \
  --require-suite --require-live-wiki --split holdout --json
```

两组都必须通过。`--all-durable` 发布还会在 Git 暂存前重跑 health 与这两组评测；
缺题集、漏标 split、内嵌测试页面或失败案例均不得降级成成功。

### `wiki sync`

```bash
python3 ~/.codex/llm-wiki/scripts/memory_sync.py status
python3 ~/.codex/llm-wiki/scripts/memory_sync.py pull
```

显式 `--path` 只允许一个 `captures/` 顶层待处理 Markdown 或 `extensions/` 数据，并在
commit 前运行高置信秘密扫描。Wiki、processed、ledger、checkpoint 与 compiler 状态只能
通过 `--all-durable` 原子发布；该路径会强制 active compiler 和全部质量门禁。

### `wiki backup` / `wiki restore`

restic 密码只能通过权限为 `0600` 的 `RESTIC_PASSWORD_FILE` 提供。配置
`RESTIC_REPOSITORY` 后运行：

```bash
python3 ~/.codex/llm-wiki/scripts/restic_backup.py backup
python3 ~/.codex/llm-wiki/scripts/restic_backup.py check
python3 ~/.codex/llm-wiki/scripts/restic_backup.py restore --snapshot latest --target <empty-dir>
```

没有实际 snapshot 与 `check` 收据时，不得称为备份已生效。恢复必须落到新的空目录，
经 doctor/哈希校验后再切换，不能原地覆盖活跃数据。

## Capture 与页面规则

- capture 是压缩后的确认事实，不是会话流水账或短期 todo；新 capture 必须使用
  `$personal-memory` 的结构化 frontmatter 并在发布前通过确定性校验。
- 保存决策用途、类型、范围、稳定性、状态、有效期、source of truth 与刷新规则。
- 页面文件名与 H1 保持一致；同一主题合并优先。
- 更新结构化页面时，把现行口径放入 `## 当前有效结论`，把旧口径保留在
  `## 历史记录`；新事实通过 `supersedes` 指向旧 id，不删除历史。
- `[[链接]]` 只用于确实应成为独立页面的概念。
- processed、ledger 与 automation memory 是运行收据，不因当前口径变化批量改写。

## 完成边界

- 写入 capture：本地捕获完成。
- 私库 push：跨电脑同步完成。
- job complete + Wiki 更新 + push：编译完成。
- restic snapshot + check：加密备份完成。
- doctor：只证明被检查项目当前通过，不替代远端 readback。
