# llm-wiki

Codex-only 的个人长期记忆系统。代码与数据分离：本仓库公开保存运行时、Skills、测试和
迁移工具；长期记忆保存在独立私有仓库 `codex-memory-vault`。

Markdown 是唯一持久真相源。搜索索引、缓存和排名信息都是可删除、可重建的本机派生
状态，不进入私有记忆仓库，也不能反向覆盖 Markdown。

## 数据流

```text
Codex task
  → personal-memory capture
  → private repo /captures
  → one active compiler
  → private repo /wiki + /ledger + /extensions
  → Git sync + optional encrypted restic snapshots
```

`~/.codex/llm-wiki/inbox` 只是兼容软链接，不维护第二份数据。其他电脑默认 reader，
只有显式 failover 能取得编译权，避免两台机器同时改 Wiki。
私库中的 `extensions/` 也是持久数据；例如 Skysight 生成的私有摘要会经秘密扫描后同步。

## 新电脑

```bash
git clone https://github.com/MeiYanDong/llm-wiki.git ~/.agents/skills/llm-wiki
git clone git@github.com:MeiYanDong/codex-memory-vault.git ~/.codex/memories
python3 ~/.agents/skills/llm-wiki/scripts/bootstrap.py --mode reader
python3 ~/.codex/llm-wiki/scripts/doctor.py --mode reader --json
```

若旧电脑不再担任编译机，再显式切换：

```bash
python3 ~/.agents/skills/llm-wiki/scripts/failover.py \
  --confirm TAKEOVER --reason "migrated to a new computer"
```

完整架构与恢复边界见 [tech spec](docs/tech-spec.md) 和
[ADR 0001](docs/adr/0001-codex-only-portable-memory.md)。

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

## 备份

Git 私库负责跨电脑同步与版本历史；restic 提供额外的端到端加密快照。存储提供商、
费用和数据驻留仍由用户单独选择，仓库只提供 provider-agnostic 工具。

## License

MIT
