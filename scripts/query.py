#!/usr/bin/env python3
"""
向 wiki 提问，LLM 基于现有页面内容回答。

用法：
  python query.py "止损和仓位管理有什么关系？"
  python query.py  # 交互模式
"""

import os
import sys
import anthropic

PAGES_DIR = os.path.join(os.path.dirname(__file__), "pages")

QUERY_PROMPT = """你是一个知识库助手。以下是用户个人 wiki 的全部内容：

{wiki_content}

---

请基于以上 wiki 内容回答用户的问题。
- 如果 wiki 中有直接相关内容，优先引用，并注明来自哪篇页面
- 如果 wiki 中没有直接答案，基于 wiki 的知识框架推断，并说明这是推断
- 回答简洁，不超过 300 字

用户问题：{question}
"""


def get_client():
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise EnvironmentError("请设置环境变量 ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=api_key)


def load_wiki() -> str:
    if not os.path.exists(PAGES_DIR):
        return "（wiki 为空）"
    parts = []
    for f in sorted(os.listdir(PAGES_DIR)):
        if not f.endswith(".md"):
            continue
        with open(os.path.join(PAGES_DIR, f), "r", encoding="utf-8") as fh:
            parts.append(f"## 页面：{f[:-3]}\n\n{fh.read()}")
    return "\n\n---\n\n".join(parts)


def ask(question: str, wiki_content: str) -> str:
    client = get_client()
    message = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=1024,
        messages=[{
            "role": "user",
            "content": QUERY_PROMPT.format(wiki_content=wiki_content, question=question)
        }],
    )
    return message.content[0].text.strip()


def main():
    wiki_content = load_wiki()
    page_count = len([f for f in os.listdir(PAGES_DIR) if f.endswith(".md")]) if os.path.exists(PAGES_DIR) else 0
    print(f"wiki 已加载：{page_count} 个页面\n")

    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
        print(f"问：{question}\n")
        print(ask(question, wiki_content))
        return

    print("进入交互模式，输入 q 退出\n")
    while True:
        try:
            question = input("问：").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question or question.lower() == "q":
            break
        print(f"\n答：{ask(question, wiki_content)}\n")


if __name__ == "__main__":
    main()
