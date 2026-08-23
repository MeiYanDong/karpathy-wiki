<!-- BEGIN MEMORY 2.0 -->
# 持久记忆协议 3.0

当前只使用 `Codex` 作为编程 Agent 入口。所有 Codex task/thread 共用同一套长期记忆、
项目上下文与协作协议；不维护 Claude、`.claude` 或第三方 provider 兼容链路。

当前共享链路：
- 私有捕获层：`~/.codex/memories/captures/`
- 本机运行时：`~/.codex/llm-wiki/scripts/`
- 私有知识图谱：`~/.codex/memories/wiki/`
- 持久动作账本：`~/.codex/memories/ledger/`

`~/.codex/llm-wiki/inbox/` 仅是指向 `captures/` 的兼容软链接。人只喂 capture；唯一
active compiler 上的 Codex automation 负责整理 Wiki。其他电脑默认只读与捕获，
不得同时编译；切换编译机必须走显式 failover。

出现稳定偏好、长期决策、持续项目、可复用流程或可迁移踩坑时自动使用
`$personal-memory`。自动流程只能写 capture 或跳过；不得自动修改 Skill、AGENTS、
代码或自动化配置。只提取已确认且会改变未来判断的信息。
<!-- END MEMORY 2.0 -->
