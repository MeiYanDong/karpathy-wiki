#!/usr/bin/env python3
"""
把 raw/ 中的文章编译成 wiki/pages/ 中的 Markdown 条目。

用法：
  python compile.py raw/某篇文章.md    # 编译单篇
  python compile.py --all             # 编译所有（跳过已有对应页面的）
  python compile.py --force --all     # 强制重新编译所有
"""

import os
import re
import sys
import anthropic

RAW_DIR = os.path.join(os.path.dirname(__file__), "raw")
PAGES_DIR = os.path.join(os.path.dirname(__file__), "pages")

COMPILE_PROMPT = """你是我个人 wiki 的编辑。

输入：一篇原始资料
任务：
1. 生成一篇 wiki 条目（200-400字），聚焦"这篇资料新增了什么知识"，用中文写
2. 用 [[双括号]] 标注 3-8 个关键概念作为反向链接，[[双括号]] 内必须用中文
3. 如果这篇和已有页面高度重叠，在正文开头注明：<!-- merge: 目标页面名 -->
4. 底部包含 ## 来源 和 ## 相关条目 两节
5. 来源作者用 [[作者名]] 格式

输出格式：
- 第一行：# 中文标题（将作为文件名）
- 其余直接输出 Markdown，不加解释

原始资料：
{content}

已有页面列表（用于判断是否重叠）：
{existing_pages}
"""


def get_client():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise EnvironmentError("请设置环境变量 ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=api_key)


def get_existing_pages():
    if not os.path.exists(PAGES_DIR):
        return []
    return [f[:-3] for f in os.listdir(PAGES_DIR) if f.endswith(".md")]


def extract_title(text: str) -> tuple[str, str]:
    lines = text.strip().splitlines()
    if lines and lines[0].startswith("# "):
        title = lines[0][2:].strip()
        return f"{title}.md", text.strip()
    return None, text.strip()


def already_compiled(raw_path: str) -> bool:
    if not os.path.exists(PAGES_DIR):
        return False
    raw_basename = os.path.basename(raw_path)
    for page_file in os.listdir(PAGES_DIR):
        if not page_file.endswith(".md"):
            continue
        with open(os.path.join(PAGES_DIR, page_file), "r", encoding="utf-8") as f:
            if raw_basename in f.read():
                return True
    return False


def compile_file(raw_path: str) -> tuple[str, str]:
    with open(raw_path, "r", encoding="utf-8") as f:
        content = f.read()

    existing = "\n".join(f"- {p}" for p in get_existing_pages()) or "（暂无）"
    client = get_client()
    message = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": COMPILE_PROMPT.format(content=content, existing_pages=existing)
        }],
    )
    return extract_title(message.content[0].text)


def main():
    os.makedirs(PAGES_DIR, exist_ok=True)
    force = "--force" in sys.argv

    if "--all" in sys.argv:
        files = [
            os.path.join(RAW_DIR, f)
            for f in sorted(os.listdir(RAW_DIR))
            if f.endswith(".md")
        ]
    elif len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        files = [sys.argv[1]]
    else:
        print("用法: python compile.py <raw文件路径> 或 --all [--force]")
        sys.exit(1)

    for raw_path in files:
        if not force and already_compiled(raw_path):
            print(f"跳过（已编译）：{os.path.basename(raw_path)}")
            continue
        print(f"编译中：{os.path.basename(raw_path)}")
        filename, body = compile_file(raw_path)
        if not filename:
            print(f"  !! 无法提取标题，跳过")
            continue
        out_path = os.path.join(PAGES_DIR, filename)
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(body)
        print(f"  -> {filename}")


if __name__ == "__main__":
    main()
