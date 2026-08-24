# Memory Maintenance automation prompt

这是 Codex-only、单写者的 Memory 2.0 编译任务，不得调用第三方 LLM/provider/API。

1. 先执行维护入口；它会校验 active compiler，先经秘密扫描发布本机
   `extensions/` 变更，再要求私库 clean 并执行 fast-forward-only pull：

   ```bash
   /bin/zsh ~/.codex/llm-wiki/scripts/run_memory_maintenance.sh
   ```

2. 读取 `~/.codex/llm-wiki/tmp/memory-compile-job-state.json`。若 state 是
   `pending_agent` 或 `in_progress`，读取 manifest，逐个处理尚未 handled 的 capture。
3. 读取 capture、相关 Wiki 页面和必要的当前 source of truth，明确选择
   `skip/create/merge`。新格式 capture 必须通过 frontmatter 校验；缺少 decision use、
   provenance 或刷新边界时优先 `skip`/`isolate`，不能靠猜测补齐。

   合并前先判断新事实是否替代旧事实。结构化 active 页面把现行口径放在
   `## 当前有效结论`，旧口径保留在 `## 历史记录` 并记录 supersession；不要把历史与
   当前状态并列追加。先编辑 `~/.codex/memory-vault/wiki/`，再执行：

   ```bash
   python3 ~/.codex/llm-wiki/scripts/compile.py mark-processed <capture> \
     --decision <skip|create|merge> \
     --summary "<short-summary>" \
     --target-page "<page.md>"
   ```

   `skip` 不传 target；`create/merge` 至少传一个实际存在的目标页。无法安全处理时使用
   `isolate --to retry|failed --reason`。
4. 不得停在 manifest。确认 job 为 complete，运行 health 与 doctor，再发布持久数据：

   ```bash
   python3 ~/.codex/llm-wiki/scripts/compile.py job-status
   python3 ~/.codex/llm-wiki/scripts/compile.py status --status-json
   python3 ~/.codex/llm-wiki/scripts/health_check.py --dry-run --json
   python3 ~/.codex/llm-wiki/scripts/evaluate.py --require-suite --require-live-wiki --split tune --json
   python3 ~/.codex/llm-wiki/scripts/evaluate.py --require-suite --require-live-wiki --split holdout --json
   python3 ~/.codex/llm-wiki/scripts/doctor.py --mode compiler
   python3 ~/.codex/llm-wiki/scripts/memory_sync.py publish \
     --all-durable --require-active-compiler \
     --message "memory: compile $(date +%F)"
   python3 ~/.codex/llm-wiki/scripts/doctor.py --mode compiler --require-clean-data
   ```

5. 任一评测、push 或 doctor 失败时如实报告，不能把本地处理说成跨电脑同步完成。
   最后的 `--all-durable` 发布会在暂存前再次执行 health 与两组 live-Wiki 评测；不要绕过。
