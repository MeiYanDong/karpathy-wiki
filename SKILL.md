---
name: karpathy-wiki
description: "Karpathy LLM Wiki 系统。人只负责喂原料，LLM 负责组织所有知识。支持四个指令：init（初始化）、ingest（收录内容）、health（健康检查）、query（提问）。触发场景：用户说 'wiki init'、'wiki ingest'、'wiki health'、'wiki query'，或直接粘贴 URL 并说要收录进 wiki。"
user_invocable: true
version: "1.0.0"
---

# karpathy-wiki

Karpathy 的核心思想：**人只决定谁的内容值得进来，LLM 负责写入和维护所有知识结构。**

wiki 由三层组成：
- `raw/`：原始素材，平铺存放，文件名带来源和日期
- `pages/`：LLM 编译的知识图谱，文件名 = 中文 H1 标题
- 三个脚本：`compile.py` / `health_check.py` / `query.py`

`$CLAUDE_SKILL_DIR` 指向本 skill 目录，脚本在 `$CLAUDE_SKILL_DIR/scripts/` 下。

---

## 指令：init

**触发**：用户说 `wiki init` 或 `初始化 wiki`

**执行**：
1. 在当前项目目录下创建 `wiki/raw/` 和 `wiki/pages/`
2. 从 skill 目录复制三个脚本到 `wiki/`：
   ```bash
   mkdir -p wiki/raw wiki/pages
   cp "$CLAUDE_SKILL_DIR/scripts/compile.py" wiki/
   cp "$CLAUDE_SKILL_DIR/scripts/health_check.py" wiki/
   cp "$CLAUDE_SKILL_DIR/scripts/query.py" wiki/
   ```
3. 告知用户：wiki 已就绪，可以开始收录内容

---

## 指令：ingest

**触发**：用户粘贴 URL 并说要收录，或说 `wiki ingest <URL>`

**完整流程**：

### 第一步：抓取内容
用 Jina 抓取（`https://r.jina.ai/` + URL），提取标题、作者、正文。
若 Jina 失败（需登录等），告知用户。

### 第二步：判断合并还是新建
扫描 `wiki/pages/` 下所有 `.md` 文件：
- 读取每个页面的 `# 标题` 和 `## 相关条目`
- 判断新内容是否与某个已有页面**高度重叠**（核心概念相同）
- **高度重叠**：合并进已有页面，在原文适当位置补充增量内容
- **新角度**：新建页面

判断原则：宁可合并，不要制造重复节点。同一个人的同一个主题，永远合并。

### 第三步：写入 raw/
文件名格式：`YYYY-MM-DD-来源标识-简短描述.md`
内容包含：来源、链接、收录日期、原文要点

### 第四步：生成或更新 pages/
**新建页面**时：
- 第一行：`# 中文标题`（文件名与此完全一致）
- 正文提炼核心知识（200-400字），用 `[[双括号]]` 标注关键概念（中文）
- 来源作者用 `[[作者名]]` 格式
- 底部：`## 来源` 和 `## 相关条目`
- raw 文件引用用反引号，不用 `[[]]`

**合并进已有页面**时：
- 在最相关的章节补充新内容
- 在 `## 来源` 里追加新来源
- 在 `## 相关条目` 里追加新链接（如有）

### 第五步：汇报
告知用户：
- 新建了哪个页面，或合并进了哪个页面
- 这篇与已有哪些页面产生了连接（`[[链接]]`）
- 如有发现跨域洞察，主动点出

---

## 指令：health

**触发**：用户说 `wiki health` 或 `健康检查`

**执行**：
```bash
cd wiki && python health_check.py --dry-run
```
列出所有被 `[[引用]]` 但没有对应页面的概念节点，询问用户是否生成。
确认后执行：
```bash
cd wiki && python health_check.py
```

---

## 指令：query

**触发**：用户说 `wiki query` 或 `问 wiki` 或直接提问并说"从 wiki 里找"

**执行**：
```bash
cd wiki && python query.py "用户的问题"
```
或直接读取 `wiki/pages/` 下所有文件，在上下文中回答。

---

## 核心规则（每次操作必须遵守）

1. **人不创建页面**：所有页面由 LLM 生成，不让用户点击链接创建空文件
2. **文件名 = H1 标题**：中文，保持完全一致，Obsidian 反向链接才能生效
3. **`[[链接]]` 只用于概念和人物节点**：raw 文件引用用反引号
4. **合并优先于新建**：同一主题不制造重复节点
5. **来源作者用 `[[]]`**：让人物节点成为图谱中的汇聚点
6. **发现跨域连接时主动点出**：这是 wiki 最有价值的输出
