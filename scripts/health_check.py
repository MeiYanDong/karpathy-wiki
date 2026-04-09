#!/usr/bin/env python3
"""
扫描 pages/ 中所有 [[链接]]，找出没有对应页面的概念节点，自动生成缺失的概念页面。

用法：
  python health_check.py           # 扫描并生成所有缺失概念页
  python health_check.py --dry-run # 只列出缺失概念，不生成
"""

import os
import re
import sys
import anthropic

PAGES_DIR = os.path.join(os.path.dirname(__file__), "pages")

CONCEPT_PROMPT = """你是我个人 wiki 的编辑。

以下是 wiki 中所有提到「{concept}」的上下文片段：

{context}

根据这些上下文，为「{concept}」写一篇独立的 wiki 概念页（150-300字）。
要求：
1. 提炼这个概念在我知识体系中的核心含义和位置
2. 用 [[双括号]] 标注相关概念（中文）
3. 底部写 ## 相关条目

输出格式：
- 第一行：# {concept}
- 其余直接输出 Markdown，不加解释
"""


def get_client():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise EnvironmentError("请设置环境变量 ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=api_key)


def extract_links(text: str) -> set[str]:
    return set(re.findall(r'\[\[([^\]|]+)(?:\|[^\]]*)?\]\]', text))


def load_all_pages() -> dict[str, str]:
    pages = {}
    if not os.path.exists(PAGES_DIR):
        return pages
    for f in os.listdir(PAGES_DIR):
        if f.endswith(".md"):
            with open(os.path.join(PAGES_DIR, f), "r", encoding="utf-8") as fh:
                pages[f[:-3]] = fh.read()
    return pages


def find_missing_concepts(pages: dict[str, str]) -> dict[str, list[str]]:
    missing = {}
    existing = set(pages.keys())
    for page_name, content in pages.items():
        for link in extract_links(content):
            if link not in existing:
                missing.setdefault(link, [])
                if page_name not in missing[link]:
                    missing[link].append(page_name)
    return missing


def gather_context(concept: str, pages: dict[str, str]) -> str:
    pattern = re.compile(r'\[\[' + re.escape(concept) + r'(?:\|[^\]]*)?\]\]')
    snippets = []
    for page_name, content in pages.items():
        if pattern.search(content):
            for para in content.split("\n\n"):
                if pattern.search(para):
                    snippets.append(f"[来自《{page_name}》]\n{para.strip()}")
    return "\n\n---\n\n".join(snippets)


def generate_concept_page(concept: str, context: str) -> str:
    client = get_client()
    message = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=800,
        messages=[{
            "role": "user",
            "content": CONCEPT_PROMPT.format(concept=concept, context=context)
        }],
    )
    return message.content[0].text.strip()


def main():
    dry_run = "--dry-run" in sys.argv
    pages = load_all_pages()
    missing = find_missing_concepts(pages)

    if not missing:
        print("✓ wiki 健康：所有 [[链接]] 都有对应页面")
        return

    print(f"发现 {len(missing)} 个缺失概念节点：\n")
    for concept, sources in sorted(missing.items(), key=lambda x: -len(x[1])):
        print(f"  [[{concept}]]  ← 被引用 {len(sources)} 次：{', '.join(sources)}")

    if dry_run:
        return

    print(f"\n开始生成缺失页面...\n")
    for concept, sources in sorted(missing.items(), key=lambda x: -len(x[1])):
        print(f"生成中：{concept}")
        context = gather_context(concept, pages)
        body = generate_concept_page(concept, context)
        out_path = os.path.join(PAGES_DIR, f"{concept}.md")
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(body)
        print(f"  -> {concept}.md")

    print(f"\n✓ 健康检查完成，已生成 {len(missing)} 个概念页面")


if __name__ == "__main__":
    main()
