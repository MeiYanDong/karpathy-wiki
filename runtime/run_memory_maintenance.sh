#!/bin/zsh
set -eu

export PATH="/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

CODEX_ROOT="${CODEX_HOME:-$HOME/.codex}"
DATA_ROOT="${MEMORY_DATA_ROOT:-$CODEX_ROOT/memory-vault}"
RUNTIME_ROOT="${MEMORY_RUNTIME_ROOT:-$CODEX_ROOT/llm-wiki}"
SCRIPTS_DIR="$RUNTIME_ROOT/scripts"
CAPTURES_DIR="$DATA_ROOT/captures"
PROCESSED_DIR="$CAPTURES_DIR/processed"
RETRY_DIR="$CAPTURES_DIR/retry"
FAILED_DIR="$CAPTURES_DIR/failed"
WIKI_DIR="$DATA_ROOT/wiki"
EXTENSIONS_DIR="$DATA_ROOT/extensions"
TMP_BASE="$RUNTIME_ROOT/tmp"
LOG_DIR="$RUNTIME_ROOT/logs"
LOG_FILE="$LOG_DIR/memory-maintenance.log"
LOCK_DIR="$TMP_BASE/memory-maintenance.lock"
PYTHON_BIN="${MEMORY_PYTHON:-/usr/bin/python3}"
COMPILE_LIMIT="${MEMORY_COMPILE_LIMIT:-10}"

mkdir -p "$TMP_BASE" "$LOG_DIR" "$PROCESSED_DIR" "$RETRY_DIR" "$FAILED_DIR" "$WIKI_DIR"
export TMPDIR="$TMP_BASE"
export TZ="${TZ:-Asia/Shanghai}"
export CODEX_HOME="$CODEX_ROOT"
export MEMORY_DATA_ROOT="$DATA_ROOT"
export MEMORY_RUNTIME_ROOT="$RUNTIME_ROOT"

acquire_lock() {
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    print -r -- "$$" > "$LOCK_DIR/pid"
    return 0
  fi

  local owner_pid=""
  if [[ -f "$LOCK_DIR/pid" ]]; then
    owner_pid="$(<"$LOCK_DIR/pid")"
  fi
  if [[ -n "$owner_pid" ]] && kill -0 "$owner_pid" 2>/dev/null; then
    print -r -- "memory-maintenance skipped: active lock owner pid=$owner_pid"
    return 75
  fi

  # A dead owner is a stale lock. Remove only the known metadata file and the
  # exact lock directory; never recursively delete an unresolved path.
  [[ -f "$LOCK_DIR/pid" ]] && unlink "$LOCK_DIR/pid"
  if ! rmdir "$LOCK_DIR" 2>/dev/null || ! mkdir "$LOCK_DIR" 2>/dev/null; then
    print -r -- "memory-maintenance failed: stale lock could not be reclaimed"
    return 76
  fi
  print -r -- "$$" > "$LOCK_DIR/pid"
}

release_lock() {
  [[ -f "$LOCK_DIR/pid" ]] && unlink "$LOCK_DIR/pid"
  rmdir "$LOCK_DIR" 2>/dev/null || true
}

acquire_lock
trap release_lock EXIT INT TERM

exec > >(tee -a "$LOG_FILE") 2>&1
print -r -- "memory_maintenance_started_at=$(date '+%Y-%m-%dT%H:%M:%S%z')"

for required_path in \
  "$SCRIPTS_DIR/capture_validate.py" \
  "$SCRIPTS_DIR/compile.py" \
  "$SCRIPTS_DIR/evaluate.py" \
  "$SCRIPTS_DIR/health_check.py" \
  "$SCRIPTS_DIR/index.py" \
  "$SCRIPTS_DIR/memory_schema.py" \
  "$SCRIPTS_DIR/memory_sync.py" \
  "$SCRIPTS_DIR/query.py" \
  "$SCRIPTS_DIR/search_index.py" \
  "$CAPTURES_DIR" \
  "$WIKI_DIR"
do
  if [[ ! -e "$required_path" ]]; then
    print -r -- "missing_required_path=$required_path"
    exit 10
  fi
done

"$PYTHON_BIN" -m py_compile \
  "$SCRIPTS_DIR/memory_paths.py" \
  "$SCRIPTS_DIR/memory_schema.py" \
  "$SCRIPTS_DIR/search_index.py" \
  "$SCRIPTS_DIR/compile.py" \
  "$SCRIPTS_DIR/capture_validate.py" \
  "$SCRIPTS_DIR/query.py" \
  "$SCRIPTS_DIR/index.py" \
  "$SCRIPTS_DIR/evaluate.py" \
  "$SCRIPTS_DIR/health_check.py" \
  "$SCRIPTS_DIR/memory_sync.py" \
  "$SCRIPTS_DIR/doctor.py"

if [[ "${1:-}" == "--dry-run" ]]; then
  "$PYTHON_BIN" "$SCRIPTS_DIR/compile.py" prepare --dry-run --limit "$COMPILE_LIMIT"
  print -r -- "memory_maintenance_result=dry_run_ok"
  exit 0
fi

if [[ "${MEMORY_SKIP_SYNC:-0}" != "1" ]]; then
  if [[ -d "$EXTENSIONS_DIR" ]]; then
    "$PYTHON_BIN" "$SCRIPTS_DIR/memory_sync.py" publish \
      --path "$EXTENSIONS_DIR" \
      --require-active-compiler \
      --message "memory: sync extension preflight"
  fi
  "$PYTHON_BIN" "$SCRIPTS_DIR/memory_sync.py" pull --require-active-compiler
fi

"$PYTHON_BIN" "$SCRIPTS_DIR/doctor.py" --mode compiler --require-clean-data
"$PYTHON_BIN" "$SCRIPTS_DIR/compile.py" prepare --limit "$COMPILE_LIMIT"
"$PYTHON_BIN" "$SCRIPTS_DIR/compile.py" job-status

weekday="$(date '+%u')"
if [[ "$weekday" == "1" || "${1:-}" == "--force-health" ]]; then
  "$PYTHON_BIN" "$SCRIPTS_DIR/health_check.py" --dry-run
else
  print -r -- "health_check=skipped weekday=$weekday"
fi

print -r -- "memory_maintenance_result=manifest_ready"
print -r -- "next_action=codex_agent_must_finish_job_then_publish_durable_data"
