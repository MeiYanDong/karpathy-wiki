---
name: personal-memory
description: "从当前 Codex 对话提取会改变未来判断的确认事实，写入经过结构校验且可同步的 Markdown captures；过滤短期过程，并把 Skill 变更只作为待确认提案。"
metadata:
  version: "4.0.0"
---

# personal-memory

这是所有 Codex task/thread 的统一长期记忆入口。它只做准入判断与 capture，
不直接创建 Wiki 页面，也不维护 Claude、`.claude` 或第三方 provider 链路。

## 唯一数据链路

```text
~/.codex/memory-vault/captures/   私有数据仓库中的原始捕获
  → 唯一 active compiler 上的 Codex automation
  → ~/.codex/memory-vault/wiki/   编译后的知识图谱
```

`~/.codex/llm-wiki/inbox/` 只是指向 `captures/` 的兼容软链接，不是第二份数据。

## Source-first

回答或写入项目信息前，优先查项目文档、代码和当前运行证据。记忆只保存未来应该
回查哪里、为什么以及哪些边界不能忘，不能替代 source of truth。

## 输出分类

- `write`：已确认且具有长期决策价值，写入一个 capture。
- `skip`：只属于本轮回复、todo、提交说明、PR 或项目文档。
- `propose_skill_update`：稳定规则可能应进入 Skill 或全局协议，但本次只记录提案。

自动触发时只能执行 `write` 或 `skip`。任何 Skill、`AGENTS.md`、自动化规则或代码
的修改，都需要用户对具体变更明确确认；不得因为自动触发而直接改配置。

## 字段化准入

每个候选先确定：

```text
source = 用户明确指令 / 项目文档 / 代码 / 工具输出 / 已验证现象
source_of_truth = 未来复查所用的文件、命令、系统或 Skill
decision_use = 未来哪个判断会因此改变
scope = global / project / repo / skill / tool / user-preference
stability = stable / drift-prone（temporary 直接 skip，不进入长期记忆）
refresh_rule = 何时必须重查 source of truth
memory_type = semantic / episodic / procedural
noise_risk = 是否只是过程、短期状态或流水账
```

`decision_use` 为空时默认 `skip`。能完整放在 README、ADR、PR、commit 或短期任务里
且不会改变未来路由的内容，也默认 `skip`。

优先写入：

- 稳定用户偏好和长期协作边界；
- 已确认的产品或技术决策、原因与影响；
- 项目 source of truth、非目标和刷新规则；
- 可迁移的“现象 → 根因 → 正确解法 → 迁移提示”。

默认不写：

- 本轮改了哪些文件、跑了哪些普通命令；
- 普通 build/test 成功记录；
- 临时 todo、下一步口头计划和会话流水账；
- 未核实的推断，或可以从当前代码直接读出的实现细节。

`semantic` 保存事实、偏好和长期决策；`episodic` 保存可复用的成功/失败经历；
`procedural` 保存会改变 Codex 行为的协作规则。项目当前状态若只是可从代码或运行环境
重读，不因为属于 `episodic` 就自动获得准入资格。

## Capture 格式

写入 `~/.codex/memory-vault/captures/YYYY-MM-DD-HHMMSS-<slug>.md`：

```md
---
memory_schema: 1
id: mem-20260824T120000-example
title: 一条明确的长期决策
memory_type: semantic
scope: project:example
status: active
stability: stable
importance: high
confidence: confirmed
captured_at: 2026-08-24T12:00:00+08:00
valid_from: 2026-08-24
valid_to: null
refresh_after: null
source_of_truth: /absolute/path/to/current/source
decision_use: 未来哪个判断会因此改变
supersedes: []
tags: [decision]
---

# 捕获 YYYY-MM-DD HH:MM

## 决策
- **决策内容**：...
  - 原因：...
  - 影响：...
  - Source of truth：...
  - 刷新规则：...

## 踩坑经验
- **现象**：...
  **根因**：...
  **正确解法**：...
  **迁移提示**：...
```

只保留有内容的章节。中文优先，路径、命令和 API 名称保留原文。一个 capture 聚合
同一决策，不为每个小修创建单独文件。`drift-prone` 记忆必须给出可机器检查的
`refresh_after` 日期；稳定记忆可以为 `null`。若新事实替代旧记忆，在 `supersedes`
中写旧记忆的 `id`，不删除历史。

写入后、同步前必须运行同一套确定性校验：

```bash
python3 ~/.codex/llm-wiki/scripts/capture_validate.py <capture-path> --strict
```

校验失败即视为 `skip` 或回到当前对话修正，不能发布不完整 capture。历史 processed
收据不需要为了新格式批量改写。

## 写入后的同步

1. 先确认文件已真实写入 `captures/`。
2. 若私有数据仓库已配置远端，发布这个明确路径：

   ```bash
   python3 ~/.codex/llm-wiki/scripts/memory_sync.py publish \
     --path <capture-path> \
     --message "memory: capture <short-topic>"
   ```

3. 只有 push 成功才说明“已跨电脑同步”；本地写入成功但 push 失败时，明确报告
   `local-only / unsynced`，不得冒充远端备份成功。
4. 默认等待 active compiler 的定时任务；只有用户明确要求立即编译时才处理 Wiki。

## 完成边界

- capture 写入：仅代表本地捕获完成。
- Git push readback：代表私库同步完成。
- job complete、capture 移入 processed、Wiki 实际更新并 push：代表编译完成。
- `handoff-check` 返回 `ready: true`：代表旧电脑的持久状态已完整到达私库远端，可用于冷迁移。
