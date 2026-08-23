# llm-wiki

Codex-only 的个人长期记忆系统。代码与数据分离：本仓库公开保存运行时、Skills、测试和
迁移工具；长期记忆保存在独立私有仓库 `codex-memory-vault`。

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

## 备份

Git 私库负责跨电脑同步与版本历史；restic 提供额外的端到端加密快照。存储提供商、
费用和数据驻留仍由用户单独选择，仓库只提供 provider-agnostic 工具。

## License

MIT
