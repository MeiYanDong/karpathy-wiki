# karpathy-wiki

一个 Claude Code Skill，把你信任的人的文章编译成可查询的思想图谱。

灵感来自 Andrej Karpathy 的想法：人只负责喂原料，LLM 负责写入和维护所有知识结构。

> 你来决定谁值得进来，AI 来决定怎么组织。

## 它能做什么

把文章一篇篇喂进去。它帮你提炼核心观点，用 `[[双括号]]` 标注概念，在笔记之间建立连接。积累够了，可以直接向它提问——它用你收录的内容回答，注明来自哪几篇。

有意思的地方：它有时会发现作者自己都没有明说的模式。喂入一个人的十几篇文章，wiki 可能综合出一句他从未直接写过的话。

## 前置条件

- [Claude Code](https://claude.ai/code)
- Python 3.x，安装 anthropic 包（`pip install anthropic`）
- [Obsidian](https://obsidian.md)（可选，用于图谱视图）
- 设置环境变量 `ANTHROPIC_API_KEY`

## 安装

```bash
git clone https://github.com/MeiYanDong/karpathy-wiki ~/.claude/skills/karpathy-wiki
```

重启 Claude Code，Skill 即生效。

## 使用

### 初始化

```
wiki init
```

在当前项目目录下创建：

```
wiki/
├── raw/       ← 原始文章存放处
├── pages/     ← AI 维护的知识图谱
├── compile.py
├── health_check.py
└── query.py
```

### 收录文章

```
wiki ingest https://文章链接
```

也可以直接粘贴文章文字，说"收录进 wiki"。

Claude Code 会自动：
1. 抓取内容
2. 判断是否与已有页面重叠（重叠则合并）
3. 保存原始记录到 `raw/`
4. 在 `pages/` 生成或更新笔记，标注 `[[概念链接]]`

### 健康检查

```
wiki health
```

扫描所有 `[[链接]]`，找出被引用但还没有对应页面的概念，自动补全。15 篇文章可以展开成 60+ 个互相连接的概念节点。

### 提问

```
wiki query 你的问题
```

基于你收录的所有内容回答，注明答案来自哪几篇笔记。

## 工作原理

三层结构：

- `raw/`：原始素材，平铺存放，文件名带来源和日期
- `pages/`：LLM 编译的知识图谱，文件名 = H1 标题（Obsidian 反向链接依赖此规则）
- 三个脚本：编译、健康检查、查询

LLM 遵守的核心规则：
- 合并优先于新建，同一主题不制造重复节点
- 文件名与 H1 标题完全一致
- `[[链接]]` 只用于概念和人物节点
- 来源作者用 `[[作者名]]` 格式，成为图谱的汇聚点

## License

MIT
