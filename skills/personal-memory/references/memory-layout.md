# Codex Memory 2.0 数据布局

当前 source of truth 是私有 Git 数据仓库 `~/.codex/memory-vault/`：

```text
captures/              未编译、processed、retry、failed 与失败状态
wiki/                  编译后的长期知识图谱
ledger/                编译动作账本
CHECKPOINT.json         最近一次持久状态摘要
compiler.json           唯一 active compiler 租约
SCHEMA_VERSION          数据格式版本
```

`~/.codex/llm-wiki/` 保存本机部署副本、临时 job state、日志和 device id，不是跨电脑
数据 source of truth。`~/.codex/llm-wiki/inbox` 仅是兼容软链接。

`~/.codex/memories/` 由 Codex 原生记忆系统管理，可能自行重建 Git baseline；不得为它
配置 llm-wiki 私库 remote，也不得把它作为 `MEMORY_DATA_ROOT`。

顶层历史文件、`daily/`、`reviews/`、`products/`、`skills/`、`rollout_summaries/` 与
`extensions/` 继续保存在私有仓库，作为旧记忆、索引和兼容资料；新增 capture 只写
`captures/`，新增图谱页面只写 `wiki/`。

换机采用冷迁移：旧电脑先完成维护，运行 `memory_sync.py handoff-check` 并取得
`ready: true`，随后停止运行。新电脑再克隆公开代码仓库与私有数据仓库，以 `--mode
reader` 执行 `scripts/bootstrap.py`；真实查询读回旧记忆后，只有通过明确 failover 才能
取得 compiler 身份。私有 Git 远端是唯一恢复链路。
