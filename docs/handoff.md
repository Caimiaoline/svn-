# SVN 工具 Agent 交接说明

更新时间：2026-08-04 10:07（UTC+8）

## 新 Agent 先执行

> 先阅读 `docs/handoff.md`，按当前状态继续开发；不要恢复旧版管理后台、发布单或
> 强制分步流程，不要擅自提交 Git，也绝不使用真实业务 SVN 做测试 commit。

仓库：`C:\Users\xiongrui\Projects\svn-tool`

```powershell
git status --short
Invoke-RestMethod http://127.0.0.1:18765/api/health
```

最终发布版健康检查正常：`ok=true`，自动扫描根目录为 `C:\`、`D:\`、`E:\`。页面：
<http://127.0.0.1:18765>。如浏览器仍加载旧资源，使用新的查询参数或 `Ctrl+F5`：

```text
http://127.0.0.1:18765/?v=handoff-20260804
```

历史服务被新实例替换后出现 `exit_code=4294967295`，通常只是旧进程被主动终止；
以最新健康接口为准。

## 产品目标和不可回退项

这是测试人员使用的 Windows 本机 SVN 配置工具。登录后直接进入目录，可自由：

- 更新客户端、服务器、大厅接口、发奖服等 SVN 工作副本；
- 查找和编辑文本配置；
- 运行客户端 `ConfigResVersion.exe`；
- 查看待提交、左右 Diff、历史版本并提交；
- 用自然语言查找不熟悉的字段；
- 针对当前文件向文档助手提问。

用户不需要理解“发布单、状态机、服务池、审计后台”等概念。禁止恢复：

- 旧版管理后台或强制步骤；
- 初始客户端/服务器选择页；
- 文件上移、下移或自定义排序；
- 另一套独立账号体系。

## 当前界面

### 登录

- 只有“自动识别登录”和“账号密码登录”。
- 自动识别复用 Windows 中 TortoiseSVN/SVN 的凭据缓存。
- 手动登录占位为“名字缩写”和“电脑密码”。
- 登录页始终在账号密码区域之前显示路径输入和“浏览选择目录”；携带专用 Header
  即可调用预登录初始化接口，即使自动扫描已发现部分目录也能继续补充。目录验证
  保存后，该目录 ID 会绑定到本次缓存凭据识别和登录目标；有缓存凭据则自动
  继续登录，否则保留账号密码登录。手动账号密码登录不提前访问 SVN 验证，凭据
  仅保存在当前进程会话并在后续 SVN 操作中使用。用户选择内部子目录时必须向上
  定位最近的 `.svn` 根目录；选择 `C:\LG` 等集合目录时向下扫描并一次保存全部
  子工作副本。名称匹配只用于分类，不参与登录。缓存检测必须逐工作副本尝试；
  全部失败时允许通过 TortoiseSVN 更新窗口完成认证后重新检测。

### 工作副本

- ID 1：`E:\rg`
- ID 2：`E:\发奖服`
- ID 3：`E:\大厅接口`
- ID 4：`E:\客户端`
- ID 5：`E:\服务器`

登录后自动进入默认目录。未匹配分类的工作副本也必须出现在顶部目录切换区，不能
因 `kind=other` 隐藏。名称包含客户端/client/前端时归为客户端；包含服务器、
服务端、接口、发奖服、server/backend/service/api 时归为服务器；其余归为其他。
识别错误由“工作副本设置”修正。
其他电脑目录不同时，可在“工作副本设置”中输入 SVN 工作副本完整路径并添加。
目录会保存在本机 SQLite，后续启动自动加载，不需要再次确认；也可从本机列表移除。
默认扫描所有本地固定磁盘，深度 6，跳过 Windows、Program Files、ProgramData、
AppData、回收站、`.git`、`.svn`、`node_modules`、虚拟环境等目录。手动目录
仍可位于扫描范围之外。

### 文件区

- “收藏 / 全部”两个视图。
- 收藏跨工作副本平铺，星标在文件名前方。
- “全部”保持真实目录树。
- 除 `.svn` 外的文件都会展示；可编辑文本扩展名由 `app/config.py` 控制。
- 二进制文件只展示，不允许文本编辑。

## SVN 更新、生成、提交和冲突

- 更新、编辑、生成版本、历史和提交是独立操作。
- 生成版本文件前自动 `svn update`；若产生冲突则停止，不打开生成器。
- 提交前自动 `svn update`；无冲突才提交。
- 所有真实 commit 必须经过页面确认。
- 提交说明可留空，自动使用当前时间。
- 提交成功后清空已提交选择和说明，再读取真实 SVN 状态；不能伪造为空。

版本生成器：

- 打开客户端根目录 `ConfigResVersion.exe`。
- pywinauto 默认勾选全部选项。
- 用户手动生成并关闭原生工具。
- 网页每 1.5 秒轮询 SVN 状态，最长约 3 分钟，变化后自动刷新待提交。

待提交和 Diff：

- 有改动时显示红点和红色数量徽标。
- Diff 使用类似 TortoiseSVN 的左右对照视图。
- 左侧原版本、右侧工作副本，按 hunk 分块；删除红色、新增绿色，显示两侧行号。

冲突：

- `conflicted` 显示红色卡片和“处理冲突”按钮。
- `.mine`、`.r数字` 归入原冲突项，不作为普通待提交文件。
- 后端验证安全路径和真实冲突状态后调用：
  `TortoiseProc.exe /command:conflicteditor`。
- 用户人工合并并标记解决，网页轮询后自动刷新。
- 绝不自动选择“本地版”或“服务器版”。
- TortoiseSVN 从 `SVN_TORTOISE_PROC`、注册表或标准安装目录查找，不随项目打包。

主要代码：

- `app/svn_service.py`
- `app/tortoise.py`
- `app/versioning/generator.py`
- `frontend/src/App.vue`
- `frontend/src/style.css`

## SVN 历史

- 文本文件支持 `svn log` 历史。
- 可预览历史内容、比较任意两个版本或与工作副本比较。
- 历史差异使用左右版本对照，左侧旧版本、右侧新版本；删除/替换用红色，
  新增/替换用绿色，超长单行会换行并只对实际变化的字符片段加深高亮。
- “恢复到此版本”只写回本地工作副本，形成未提交修改。
- 恢复绝不自动 commit。

实现：`SvnService.history`、`read_at_revision`、`diff_revisions`、
`restore_at_revision`。

## 意图搜索

当前是有本地证据校验的两阶段搜索，不是完整 RAG：

1. 模型扩展中英文关键词、代码词根和 camelCase。
2. 本地索引召回真实候选。
3. 模型只根据可信 candidate ID 排序和解释。
4. 服务端重新读取文件，验证工作副本、路径、行号和原文。
5. 模型不可用或输出无效时退回本地规则搜索。

提示词：

- `app/prompts/query_expansion.txt`
- `app/prompts/candidate_ranking.txt`

DeepSeek 可能返回超过 8 个扩词，`IntentSearchEngine._expand()` 会校验、去重并
截取前 8 项，不会因此让整个搜索失败。

已验证的真实查询：

- “royal 大厅每周每日返利游戏列表的排除控制字段在哪里”
  - `E:\大厅接口\ROOT\WEB-INF\classes\royal_config_s.txt:94`
  - `E:\客户端\config\royal_config_c.txt:97`
  - 字段 `rebateExcludeGames`
- “修改皇家大厅晋级礼金的地方”
  - `base_config.properties`
  - `royal_gift_money_level/min/keep`

搜索结果交互：

- 最多 10 条，每页 5 条，最多两页；新搜索回到第一页。
- 结果栏右上角可关闭，避免遮挡视野。
- 工作副本标签显示在结果右侧。
- 点击结果会切换工作副本、打开文件、滚动编辑器并黄色选中证据行。
- 长行使用文件行比例估算内部滚动，再用 `setSelectionRange()` 精确选中。
- 结果可选标注“有用 / 无关”；按钮默认隐藏，鼠标移入或键盘聚焦时显示。
- 标注不是强制步骤。

RAG 标注：

- `POST /api/intent-feedback` 保存标注。
- 服务端保存前重新验证路径、行号和原文。
- 数据写入本地 SQLite 的 `intent_feedback` 表。
- 管理员可通过 `GET /api/intent-feedback/export` 导出。
- 保存的是后续 RAG/重排训练资料；当前不会立即自动训练模型。
- 数据模型和迁移：`app/db/models.py`、
  `migrations/versions/0003_intent_feedback.py`。

## 模型和中转站

OpenAI 兼容中转站：

- Base URL：`https://ai.pocketcity.com/v1`
- Chat API：`POST /v1/chat/completions`
- 认证：`Authorization: Bearer ...`
- 模型列表：`GET /v1/models`
- API Key 已存在 Windows 当前用户环境变量，禁止在本文、代码、日志、Git 或前端
  包中记录明文。
- 用户曾在对话中粘贴过 Key；不要在后续回答中复述，建议用户有空时轮换。

环境变量：

- `SVN_LLM_BASE_URL`
- `SVN_LLM_API_KEY`
- `SVN_LLM_MODEL`
- `SVN_CHAT_MODEL`
- `SVN_CHAT_ADVANCED_MODEL`
- `SVN_LLM_TIMEOUT_SECONDS`

若 PocketCity Base URL 只配置根域名，服务端会自动补 `/v1`。

### 意图搜索模型

- 当前服务器模型：`DeepSeek-V4-Pro`。
- 页面仍支持服务器、本机和账号三种意图搜索模型配置。
- 用户账号 Key 使用 Fernet 加密；本机模式沿用前端 localStorage。

### 文档助手模型

- 默认免费模型：`DeepSeek-V4-Pro`。
- “高级模型”开关默认关闭，非自动切换。
- 用户认为免费模型效果不佳时可手动开启。
- 高级模型：`gpt-5.6-sol`。
- 每条回答显示实际使用的模型。
- 文档助手固定使用服务器中转站凭据，不跟随意图搜索的本机/账号模式。
- 授权试用包在打包时临时注入当前中转站配置，因此解压后文档助手开箱即用；
  普通源码和普通 `build.ps1` 构建仍不包含凭据。

## 当前文件文档助手

- 打开文本文件后，右下角出现可收起的小聊天框。
- 以当前文件为主，通过现有意图索引补充少量相关配置片段。
- 快捷问题：解释字段、修改建议、检查风险、关联配置。
- 只提供建议，不写文件、不保存、不提交。
- 请求携带文件 SHA；文件变化后拒绝基于旧内容回答。
- 聊天在当前浏览器本地保留最近 40 条消息；切换文件后继续保留，可手动清空。
- 发送给后端的最近 6 条历史中，单条超过 4000 字符时保留首尾并截断，避免长
  JSON 回答导致 FastAPI 422；结构化 API 错误会展开字段和原因，不再显示
  `[object Object]`。
- 消息记录提问时的工作副本和文件路径；重试或修改旧问题时会先恢复对应文件。
- 回答期间可停止；用户消息支持修改和重试，助手回答支持重试。
- “跨文档提问”可手动开启：当前文件只占少量上下文，其余来源优先从其他配置
  文件召回，并继续经过路径、行号、原文和 SHA 校验。
- 审计只记录工作副本、路径和引用数量，不记录问题、回答或文件内容。

引用安全：

- 模型只能返回服务端提供的 source ID。
- 服务端回填工作副本、路径、SHA/SVN 版本、行号和原文。
- 编造的 source ID 会被拒绝。
- 点击引用复用搜索结果的工作副本切换、文件打开、行定位和黄色高亮。
- 已预留 `documentation` 和 `rag_document` 引用类型。

实现：

- `app/document_chat.py`
- `app/prompts/document_chat.txt`
- `POST /api/document-chat`
- `frontend/src/App.vue`

## RAG 方向

完整 RAG 仍然暂缓，不要主动开始大规模向量基础设施改造。用户期望的长期方向：

- 文件说明卡；
- 字段语义卡；
- 原始路径、行号、SVN 版本、SHA 和证据；
- SHA256 增量更新；
- 关键词与向量混合召回；
- 最终回到本地原文件验证。

可优先评估现成方案：

1. 公司允许上传时评估智谱托管知识库；
2. 飞书 Aily 有正式 API 时评估其权限继承；
3. 文件不能出公司时评估内网 Dify、FastGPT、MaxKB 或 RAGFlow。

`Qwen3-Embedding-8B` 的 `/v1/embeddings` 已测可用，4096 维、约 1.27 秒，
尚未集成。中转站有聊天模型不代表拥有对应厂商的知识库产品权限。

## 安全约束

- SVN 命令使用参数数组，不经过 shell 拼接。
- 构建时从 SlikSVN 官方地址下载 1.14.5 x64 包，固定 SHA256 校验并管理解压，
  同时从构建机复制实测兼容公司 `svn://` SASL 认证的 TortoiseSVN CLI、运行库
  和许可证。发布版优先使用系统 TortoiseSVN CLI，其次使用包内 TortoiseSVN
  CLI，SlikSVN 仅作最终备用。启动选择完成后通过 `SVN_EXECUTABLE` 固定绝对
  路径，业务命令不得再次依赖 PATH 解析。
- 不在数据库或日志保存 SVN 密码。
- API Key 禁止写入仓库、文档、日志或前端静态资源。用户已明确授权仅在
  `build-trial.ps1` 生成的两人试用包中嵌入当前限额中转站凭据；该凭据必须视为
  可被试用者提取，不得把试用 ZIP 公开分发。
- 文件访问必须经过工作副本内安全路径、扩展名和大小校验。
- 文件保存保留 UTF-8 BOM、GB18030、Big5 和原换行风格。
- 保存使用 SHA256 乐观锁。
- 同一工作副本写操作使用进程锁和跨进程文件锁。
- 模型输出必须经过 schema、ID 和本地文件证据校验。
- 真实业务 SVN 只允许用户查看、编辑和确认提交。
- Agent 禁止在 `E:\` 真实业务工作副本执行测试 commit。
- commit 测试只能使用临时 SVN 仓库或前端 mock。

## 技术架构

- 后端：Python 3.11、FastAPI、SQLAlchemy、SQLite
- SVN：原生 `svn` CLI
- 前端：Vue 3、TypeScript、Vite
- Windows UI：pywinauto、TortoiseSVN 外部进程
- 打包：PyInstaller onedir

核心文件：

- `app/main.py`：API、鉴权、CSRF、静态资源
- `app/svn_service.py`：SVN、文件、历史、安全路径和锁
- `app/intent/`：索引、召回、模型扩词/排序
- `app/document_chat.py`：当前文件聊天和引用验证
- `app/tortoise.py`：冲突编辑器检测和启动
- `app/svn_bootstrap.py`：现有 SVN 匹配、官方下载、校验和便携环境配置
- `app/startup_progress.py`：首次补全 SVN 环境的原生进度窗口
- `app/llm_settings.py`：账号模型配置加密
- `app/db/models.py`：SQLite 数据模型
- `frontend/src/App.vue`：主要界面和交互
- `frontend/src/style.css`：样式
- `scripts/verify.ps1`：完整验证
- `scripts/build.ps1`：完整验证、前端构建、E2E、PyInstaller
- `scripts/build-trial.ps1`：验证后临时注入用户环境中的模型配置，生成试用 ZIP

## 测试和构建策略

用户明确要求：

- 小改动不需要完整回归，只运行相关定向测试、类型检查和必要构建。
- 大改动必须运行 `scripts/verify.ps1`；涉及发布包时运行 `scripts/build.ps1`。
- UI 改动应尽量在浏览器实际验证。

2026-08-04 试用包完整回归：

- Ruff：通过
- Pytest：39 项通过
- Vue TypeScript：通过
- Vitest：10 项通过
- Playwright：1 项通过
- Vite：通过
- PyInstaller：通过

Windows 开箱即用试用包：`dist\svn-tool-trial-20260804-182350.zip`，约 44.22 MB。
包内新增完整 SlikSVN 1.14.5 命令行环境和许可证。默认端口已从
`8000` 改为 `18765`。已在清空进程模型环境变量、并从 PATH 移除 SVN 后启动
发布版验证：

- `/api/health` 正常；
- 内置模型配置可用；
- 免费模型为 `DeepSeek-V4-Pro`；
- 高级模型为 `gpt-5.6-sol`；
- 在 PATH 中完全没有 SVN 且模型环境变量清空时，发布版能直接使用包内
  `1.14.5-SlikSvn` 启动，`/api/health` 和前端静态资源正常；
- 构建阶段的官方下载、SHA256 校验、MSI 管理解压分支实测通过；
- 发布版自动扫描 `C:\`、`D:\`、`E:\`，发现 5 个工作副本，分类结果为 1 个
  客户端、3 个服务器和 1 个其他；“其他”会在主界面正常显示；
- 发布版以空扫描目录启动时 `hasWorkspaces=false`，预登录添加 `E:\rg` 后变为
  `true`，缓存凭据登录和内置模型配置均正常；
- ZIP 不含 `.env`、开发数据库、数据目录或临时凭据源码。

已知非阻断警告：FastAPI/Starlette TestClient 对当前 httpx 的上游弃用警告。

## 当前 Git 状态

仓库当前所有项目文件仍显示为未跟踪，`git diff` 为空：

```text
?? .gitignore
?? CHANGELOG.md
?? README.md
?? alembic.ini
?? app/
?? docs/
?? frontend/
?? migrations/
?? pyproject.toml
?? requirements.txt
?? run_server.py
?? scripts/
?? start.ps1
?? svn-tool-handoff.zip
?? tests/
```

用户从未要求 Git commit。新 Agent 不要擅自 `git add`、commit 或覆盖现有文件。

## 新 Agent 工作规则

1. 先读本文，再按需读 `docs/product.md`、`docs/architecture.md`。
2. 检查当前未跟踪文件，不要假设 `git diff` 能显示这些改动。
3. 检查健康接口；必要时重启服务。
4. 不恢复旧管理后台、强制流程或文件排序。
5. RAG 仍暂缓，除非用户重新明确要求。
6. 真实业务 SVN 禁止自动测试 commit。
7. 小改动做定向验证，大改动做完整回归。
8. UI 文案使用“更新目录、改配置、生成版本、待提交、提交成功”等业务语言。
9. 用户偏好直接得到可运行结果，不喜欢冗长方案或重复提问。
