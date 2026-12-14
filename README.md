# leetcode-coach-mcp · v0.2.0

[![CI](https://github.com/mumingcgy/leetcode-coach-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/mumingcgy/leetcode-coach-mcp/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

用 MCP 把力扣中国站和 LeetCode 国际站的刷题记录变成可复习的错题本，内置国内大厂（字节 / 小红书 / 阿里 / 腾讯）定向高频排期与本地 Agent 面经题库双向联动。服务端负责只读查询、统计、推荐和本地存储，讲解由连接它的 AI 客户端完成，无需单独配置模型 API Key。

## Quickstart

Install Python 3.11+ and uv. From this directory, run `uv sync` and `uv run leetcode-coach-mcp`. The server waits for MCP messages on stdio. Use the client configuration below to connect. Set `LEETCODE_SITE=com` for English problems. Public access needs no cookies. Set your profile slug for recent accepted submissions. After publication on PyPI, use `uvx leetcode-coach-mcp`.

## 本地启动

```sh
cd /path/to/leetcode-coach-mcp
uv sync --locked
uv run leetcode-coach-mcp
```

启动后等待 JSON-RPC 输入，无欢迎语。按 Ctrl+C 退出。可将 `.env.example` 复制为本地私有的 `.env`，然后使用 `uv run --env-file .env leetcode-coach-mcp`。默认只读取进程环境变量。

## Claude Desktop 和 Cursor

把下方配置合并到 Claude Desktop 的 `claude_desktop_config.json` 或 Cursor 的 `~/.cursor/mcp.json`。将目录换成本机绝对路径，填入个人主页 URL 中的用户名标识，重启客户端。桌面应用找不到 uv 时，使用 `(Get-Command uv).Source` 给出的完整路径。

```json
{
  "mcpServers": {
    "leetcode-coach": {
      "command": "uv",
      "args": ["--directory", "/path/to/leetcode-coach-mcp", "run", "leetcode-coach-mcp"],
      "env": {
        "LEETCODE_SITE": "cn",
        "LEETCODE_USERNAME": "",
        "LEETCODE_TIMEZONE": "Asia/Shanghai"
      }
    }
  }
}
```

发布到 PyPI 后，两款客户端也可使用以下配置。

```json
{
  "mcpServers": {
    "leetcode-coach": {
      "command": "uvx",
      "args": ["leetcode-coach-mcp"],
      "env": {"LEETCODE_SITE": "com"}
    }
  }
}
```

## DeepSeek Harness (`dsh`)

- **方式一：使用 `dsh-mcp-client-manager` 可视化面板（推荐）**
  - Command：`uv`（Windows 桌面端建议使用 `(Get-Command uv).Source` 的完整路径）
  - Args（每行一个，不要带引号和 `-`）：`--directory`、`/path/to/leetcode-coach-mcp`、`run`、`leetcode-coach-mcp`（发包后可直接填 `command: uvx`，`args: leetcode-coach-mcp`）
  - Env：按需填写 `LEETCODE_SITE`、`LEETCODE_USERNAME`、`LEETCODE_SESSION`、`LEETCODE_NOTES_DIR`、`LEETCODE_INTERVIEW_KB_DIR`
- **方式二：手动配置 `cordis.patch.yml`**（放入对应 profile 的 `cordis.patch.yml`，必须挂在 `- insert:` 下）：

```yaml
- insert:
    - id: mcp-leetcode-coach
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: leetcode-coach
        transport: stdio
        command: uvx
        args:
          - leetcode-coach-mcp
        env:
          LEETCODE_SITE: cn
          LEETCODE_TIMEZONE: Asia/Shanghai
```

## 配置与隐私

| 环境变量 | 默认值 | 用途 |
| --- | --- | --- |
| LEETCODE_SITE | cn | cn / com，也接受 leetcode.cn / leetcode.com |
| LEETCODE_USERNAME | 空 | 公开近期 AC 的用户主页标识 |
| LEETCODE_SESSION | 空 | 当前站点的同名 Cookie 值，启用登录模式 |
| LEETCODE_CSRF_TOKEN | 空 | 当前站点的 csrftoken 值，可选 |
| LEETCODE_DB_PATH | ~/.leetcode-coach/coach.db | SQLite 文件，建议使用绝对路径 |
| LEETCODE_TIMEZONE | Asia/Shanghai | IANA 时区名，随包安装 tzdata |
| LEETCODE_NOTES_DIR | ~/.leetcode-coach/notes | 指定独立的 Markdown 导出目录 |
| LEETCODE_INTERVIEW_KB_DIR | 未设置 | 可选的本机 Markdown 面经库目录 |

**Cookie 等同于账号访问权限。** 只在受信任的本机配置自己的凭据。在已登录浏览器的开发者工具中打开当前站点的 Cookie 存储，只取对应值。不要复制整个 Cookie 头，不要将值发给模型、写入仓库、截图或粘贴到 issue。切换站点时同步更换或清除凭据。建议为不同账号指定不同数据库。登录失效时更新环境变量并重启。

服务器只向选定站点的 HTTPS GraphQL 端点发送只读请求，不跟随重定向，不记录请求头或原始错误响应。stdout 专用于 MCP，日志走 stderr。数据库按站点隔离，明文存储非会员题缓存（24 小时）、已知 AC 标识、笔记及复习历史。限制数据库和配置文件的访问权限。

**提交代码默认会发送给 MCP 客户端**，客户端可能将其交给模型。使用 `include_code=false` 可关闭错误代码获取。错误信息和用例仍可能含敏感内容。服务器不会自动保存提交代码，手动写入 `wrong_code_snippet` 的内容会随错题和复习资源返回。请先脱敏。题面、代码和笔记均应视为外部数据。

## 大厂面试冲刺

v0.2.0 共提供 12 个工具、4 个资源和 4 个提示词。新功能可离线使用。首次启动自动在已有 SQLite 库中新增题单和计划表。

| 公司标识 | 可用别名 | 内置题数 |
| --- | --- | ---: |
| bytedance | 字节、字节跳动、tt、tiktok | 32 |
| xiaohongshu | 小红书、xhs、red | 32 |
| alibaba | 阿里、阿里巴巴、淘天、阿里云、ali | 32 |
| tencent | 腾讯、鹅厂、tx、wechat | 35 |

2026-12-14 社区公开面经参考快照。选题参考[字节手撕汇总](https://cyberspace-cs.github.io/zero2Leetcode/05_interview/coding/bytedance-202604/index.html)、[小红书面经](https://api-cdn.nowcoder.com/discuss/939318283918905344?sourceSSR=users)、[阿里题单](https://qiuzhiwang.vip/sfxx/albb.html)、[腾讯手撕汇总](https://cyberspace-cs.github.io/zero2Leetcode/05_interview/coding/tencent-202604/index.html)与[国内后端通用题型](https://developer.cloud.tencent.com/article/2756554)。每份清单也纳入了可迁移的同类练习。题目元数据经力扣中国站核验。frequency 取 1–5，为人工估计的相对热度；追问用于模拟面试。没有逐题统计样本，不能据此推算出题概率或认定某公司考过某题。

可直接向 AI 说「用 company_interview_sprint 带我准备字节和小红书面试，14 天，每天最多 3 道，重点练堆和滑动窗口，把到期错题一起排上」。也可以按下列顺序调用。

1. 读取 `leetcode://companies/catalog` 查看合并后的题数。用 `get_company_problems` 查询单家公司，可传 `difficulty`、`tag`、`limit` 和 `only_unsolved`。默认排除本地已知 AC。传 `only_unsolved=false` 可查看全部题，每题的 `solved` 表示本地是否已有 AC 记录。
2. 调用 `generate_company_study_plan`，参数示例如下。companies 也接受以逗号或顿号分隔的字符串。days 支持 1–90，daily_target 支持 1–10。

```json
{
  "companies": ["字节", "小红书"],
  "days": 14,
  "daily_target": 3,
  "focus_tags": ["heap-priority-queue", "sliding-window"],
  "include_reviews": true,
  "save_plan": true
}
```

3. 从 `leetcode://plans/current` 读取本站最近保存的计划。未生成时返回 null。预览时用 `save_plan=false`。每天的 `reviews` 包含当日到期题，逾期放第 1 天，复习不占新题额度。只排当前已知到期日，更新复习结果后可重新生成。

跨公司按 slug 去重。基础优先级为热度总和 × 2 加薄弱标签权重总和 × 2.5，每多命中一家公司加 3 分，命中缓存内未掌握错题的相似题加 3 分，每命中一个指定标签加 4 分。按热身、攻坚、强化阶段调整难度与同日主题。排除已知 AC，仍未掌握的错题除外。放入复习栏的题不会再排为新题。候选不足时下调每日数量，不重复填充。

### 更新题单

`import_company_list` 接受以下参数。也可用 `file_path` 替代 items，读取本机不超过 2 MiB 的 UTF-8 JSON 数组或带同名表头的 CSV，CSV 的 tags 可用竖线分隔。单次 1–5000 条。只需提供 title_slug，默认题名同 slug、难度 Medium、热度 3。

```json
{
  "company": "团队A",
  "merge": true,
  "items": [
    {"title_slug":"lru-cache","title":"LRU 缓存","difficulty":"Medium","tags":["design","hash-table"],"frequency":5,"interview_note":"如何支持过期时间？"}
  ]
}
```

可选字段缺失、CSV 单元格留空、仅含空白或 JSON 值为 null 时均使用默认值。标签默认为空列表，追问默认为空字符串。热度不接受布尔值或超出 1–5 的数字。

同公司同题用导入记录整条覆盖，跨站共享。merge=false 会替换该公司全部自定义记录，内置题单保留。先校验整批数据，再事务写入。

## 错题与 Agent 面经联动

`save_mistake_note` 默认在 SQLite 保存后自动生成 `<title_slug>.md` 和 `INDEX.md`，返回 note_path 与 related_agent_topics。写入失败返回 export_warning，数据库记录保留。设 `auto_export=false` 可关闭本次导出。使用 `export_mistake_notes` 批量重新生成，或传 title_slug 单独更新；update_index=false 可跳过索引。复习结果和题单改变后，重新导出可刷新笔记快照。

**请为导出设置专用目录。** 同名生成文件会覆盖，代码片段也会明文写入。不同站点或账号应使用不同导出目录。请将手写内容保存在独立的面经库。笔记包含 YAML frontmatter、错因与模板、模拟追问、专题和本地链接。跨盘符无法用相对路径时采用文件 URI。

内置 12 个专题，涵盖缓存、DAG、RAG、上下文压缩、路由、搜索树、快照、图谱、文档切分、工具并发、流式解析和采样。用 `cross_reference_interview_kb` 传入 `{"query":"RAG"}` 可反查个人错题和公司题目，用 `{"title_slug":"lru-cache"}` 可查对应的工程场景。未配置面经库时仍可使用内置关联。启用本地扫描后，每次最多读取 500 份不超过 512 KiB 的 UTF-8 Markdown，跳过隐藏路径、链接和 node_modules。返回匹配的相对路径、标题、标签与分数，相关元数据会进入 MCP 客户端。

即使一道题未收录在内置专题中，只要面经正文或 YAML frontmatter 提到完整题目标识（如 `trapping-rain-water` 或 `[[trapping-rain-water]]`），按题查询和笔记导出都会优先关联该文档。匹配时忽略自动生成的托管块。

回写前先用下列参数预览。确认 preview 中的链接后，在同一请求中明确设置 `"dry_run": false` 才写盘。

```json
{
  "title_slug": "lru-cache",
  "kb_file": "Agent/缓存策略.md",
  "write_backlink": true,
  "dry_run": true
}
```

目标必须是面经库内已有的 .md 文件。只更新 `<!-- leetcode-coach:start -->` 与 `<!-- leetcode-coach:end -->` 之间的托管内容，首次追加至文末。标记残缺或重复时拒绝写入。指定题目时请先导出相应笔记，以免产生未解析链接。

## 使用示例

- 「用今日一题辅导我，每次只问一个问题。等我回答后再给提示。」
- 「复盘今天的提交，不读取代码。把重复出错的知识点按次数排序，挑一个最值得复习的。」
- 「把 two-sum 的错误记为 WA。我先插入再查找导致重复使用同一下标，下次先查补数再插入。」
- 「从 Hot 100 推荐 3 道 Medium 数组题，说明和我的错题有什么联系。」

| Tool | 行为 |
| --- | --- |
| `get_today_summary` | date 可填 YYYY-MM-DD。按题去重统计完成数和难度，标签和尝试数包含未通过题。公开模式可传 username，登录模式只看当前账号 |
| `get_wrong_submissions` | 最近 days 个自然日含今天，默认 1 天、20 条，最多 100 条。按返回记录统计错误标签，附用例或报错摘要 |
| `get_problem_detail` | title_slug 如 two-sum，daily=true 优先使用站点当期每日一题。含 Markdown、提示、标签、相似题链接 |
| `recommend_problems` | limit 默认 5，最多 50；difficulty 为 Easy / Medium / Hard；tag 用英文 slug 如 hash-table；study_plan 为 hot100 / interview150 |
| `save_mistake_note` | 必填 title_slug、error_type、root_cause、key_takeaway。可传 tags、difficulty、title、wrong_code_snippet。缺失元数据尝试补全，离线照常保存 |
| `get_due_reviews` | 包含逾期，include_upcoming_days 可扩大到未来 N 天 |
| `record_review_result` | title_slug、passed 和可选 note。每次调用记一次结果，可提前复习 |

JSON 资源 `leetcode://profile/weak-tags` 和 `leetcode://reviews/today` 提供弱项和待复习清单。使用 `daily_review_report` 生成日报，`socratic_tutor(title_slug, user_attempt)` 分三轮引导思考，`mistake_postmortem(title_slug, wrong_code)` 分析反例和复杂度。后两个提示的第二个参数可省略。



## 开发与发布检查

```sh
uv sync --locked
uv run pytest
uv run ruff check
uv run ruff format --check
uv build
```

测试使用临时 SQLite、MockTransport、内存 MCP 会话及真实 stdio 子进程，无需账号或在线接口。发布前请在两站用自己的账号核对分页、错误详情及已通过题过滤。上游 GraphQL 接口可能变更，相关查询集中在 `queries.py`。遇到限流请减少请求并稍后重试。

本项目为独立社区工具，与 LeetCode 无隶属关系。请遵守站点规则。MIT 许可适用于项目代码，题面及第三方内容权利归原权利人所有。
