<!-- BEGIN MEMORY 2.0 -->
# 持久记忆协议 4.0

当前只使用 `Codex` 作为编程 Agent 入口。所有 Codex task/thread 共用同一套长期记忆、
项目上下文与协作协议；不维护 Claude、`.claude` 或第三方 provider 兼容链路。

当前共享链路：
- 私有捕获层：`~/.codex/memory-vault/captures/`
- 本机运行时：`~/.codex/llm-wiki/scripts/`
- 私有知识图谱：`~/.codex/memory-vault/wiki/`
- 持久动作账本：`~/.codex/memory-vault/ledger/`

`~/.codex/memories/` 是 Codex 原生记忆目录，不作为 llm-wiki 私库，也不修改它的 Git
配置。llm-wiki 的私有 Git source of truth 只有 `~/.codex/memory-vault/`。

`~/.codex/llm-wiki/inbox/` 仅是指向 `captures/` 的兼容软链接。人只喂 capture；唯一
active compiler 上的 Codex automation 负责整理 Wiki。换机采用冷迁移：旧电脑先完成
远端同步并停止运行，新电脑以 reader 恢复和验证旧记忆后，再通过显式 failover 取得
compiler 身份。不得双机并行编译；私有 Git 远端是唯一恢复链路。

出现稳定偏好、长期决策、持续项目、可复用流程或可迁移踩坑时自动使用
`$personal-memory`。自动流程只能写 capture 或跳过；不得自动修改 Skill、AGENTS、
代码或自动化配置。只提取已确认且会改变未来判断的信息。

当请求依赖既往偏好、历史决策、已知项目、长期工作流或“之前/继续/还记得”等上下文时，
先运行：

```bash
python3 ~/.codex/llm-wiki/scripts/query.py "<当前问题>" --json
```

先读取 JSON 中的命中片段与来源；只有需要编辑页面、核对冲突或追溯完整历史时，才读取
候选 Markdown 全文。纯翻译、单条命令、当前时间等自包含请求跳过检索。
记忆只负责定位证据；项目状态、价格、部署、权限或其他会漂移的事实仍须回查当前 source
of truth。默认忽略 `expired` 和 `superseded` 记忆；只有明确询问历史时才使用历史模式。
<!-- END MEMORY 2.0 -->
