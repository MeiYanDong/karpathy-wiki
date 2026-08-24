# llm-wiki

Codex-only 的个人长期记忆系统。代码与数据分离：本仓库公开保存运行时、Skills、测试和
迁移工具；长期记忆保存在独立私有仓库 `codex-memory-vault`。

Markdown 是唯一持久真相源。搜索索引、缓存和排名信息都是可删除、可重建的本机派生
状态，不进入私有记忆仓库，也不能反向覆盖 Markdown。

私有仓库固定克隆到 `~/.codex/memory-vault/`。`~/.codex/memories/` 是 Codex 原生记忆
目录，会由 Codex 自己初始化和更新；llm-wiki 不把它当 Git 远端工作区，也不会修改其
Git 配置。

## 数据流

```text
Codex task
  → personal-memory capture
  → private repo /captures
  → one active compiler
  → private repo /wiki + /ledger + /extensions
  → private Git remote
```

`~/.codex/llm-wiki/inbox` 只是兼容软链接，不维护第二份数据。其他电脑默认 reader，
只有显式 failover 能取得编译权，避免两台机器同时改 Wiki。
私库中的 `extensions/` 也是持久数据；例如 Skysight 生成的私有摘要会经秘密扫描后同步。

## 更换电脑

当前采用冷迁移：旧电脑完成同步并停止运行后，新电脑才取得 compiler 身份，不维护双机
并行编译。关闭旧电脑前先完成维护并取得 `ready: true` 的远端一致性回执：

```bash
/bin/zsh ~/.codex/llm-wiki/scripts/run_memory_maintenance.sh
python3 ~/.codex/llm-wiki/scripts/memory_sync.py handoff-check
```

`handoff-check` 会 fetch 私库远端，并同时验证本机仍是 active compiler、没有未结束的编译
任务、工作区干净且本地 HEAD 与 `origin/main` 完全一致。任一项不通过都不能把旧电脑视为
可安全退役。

旧电脑停止运行后，在新电脑执行：

```bash
git clone https://github.com/MeiYanDong/llm-wiki.git ~/.agents/skills/llm-wiki
git clone git@github.com:MeiYanDong/codex-memory-vault.git ~/.codex/memory-vault
python3 ~/.agents/skills/llm-wiki/scripts/bootstrap.py --mode reader
python3 ~/.codex/llm-wiki/scripts/doctor.py --mode reader --json
```

先用 query 验证新电脑能读取一条已知旧记忆，再显式接管唯一 compiler：

```bash
python3 ~/.codex/llm-wiki/scripts/query.py "换电脑后如何恢复长期记忆?" --json
python3 ~/.agents/skills/llm-wiki/scripts/failover.py \
  --confirm TAKEOVER --reason "migrated to a new computer"
python3 ~/.codex/llm-wiki/scripts/doctor.py --mode compiler --json
```

完整架构与恢复边界见 [tech spec](docs/tech-spec.md) 和
[ADR 0003](docs/adr/0003-git-only-cold-device-handoff.md)、
[ADR 0004](docs/adr/0004-separate-native-memory-and-private-vault.md)。

## 工程门禁

```bash
python3 -m pip install -e '.[dev]'
make check
```

门禁包括 Ruff 格式与 lint、mypy、pytest、zsh 语法、Skill 元数据校验和高置信秘密扫描。
实际发布方式是本机 bootstrap/deploy，因此 CI 也在临时 HOME 中执行安装与关键路径测试；
没有伪造云部署步骤。

可靠保存与有效召回分开验收：状态机、同步和恢复测试不能替代 paraphrase、当前/历史、
冲突与拒答评测。详细验收见 [story cards](docs/stories/quality-baseline.md)，检索架构见
[ADR 0002](docs/adr/0002-markdown-source-hybrid-recall.md)。

## 召回与质量命令

```bash
# 新 capture 在发布前执行相同的结构化校验
python3 ~/.codex/llm-wiki/scripts/capture_validate.py <capture.md> --strict

# SQLite/FTS5 只是可重建的本机索引
python3 ~/.codex/llm-wiki/scripts/index.py rebuild --json
python3 ~/.codex/llm-wiki/scripts/index.py status --json

# 默认只返回当前有效记忆；显式追溯时才加 --history
python3 ~/.codex/llm-wiki/scripts/query.py "<当前问题>" --json

# 私有题集分为调优集和冻结验收集；任何一组缺失都会失败
python3 ~/.codex/llm-wiki/scripts/evaluate.py --require-suite --require-live-wiki --split tune --json
python3 ~/.codex/llm-wiki/scripts/evaluate.py --require-suite --require-live-wiki --split holdout --json
```

召回模式当前是无网络依赖的本地词法混合检索，不把未启用的语义模型包装成“已上线”。
索引损坏时会从 Markdown 重建；无法使用持久索引时会明确标记 degraded 并退回内存检索。
编译机执行 `memory_sync.py publish --all-durable` 时会在 Git 暂存前再次强制运行 health、
tune 与 holdout；缺失私有题集、使用内嵌假页面或任一案例失败都会阻止提交与 push。

## 持久化边界

私有 Git 远端是当前唯一跨电脑持久化与恢复链路。仅在本地写入、commit 或看到脚本成功
都不足以证明换机可恢复；旧机 `handoff-check` 必须返回 `ready: true`，新机还必须完成
clone、reader doctor 和真实 query readback。用户明确选择不维护第二套加密备份工具。

## License

MIT
