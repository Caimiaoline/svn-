# 架构说明

## 组件

- Vue 3 前端：单页配置编辑器、跨工作副本意图搜索和 SVN 历史版本面板。
- FastAPI：同源 REST API、会话、CSRF 和静态资源。
- WorkspaceManager：扫描根目录、登记分类、创建 SVN 服务池。
- SvnService：使用参数数组调用原生 `svn`，负责读写、Diff、更新、提交和回滚草稿。
- ReleaseService：客户端/服务器分步发布状态机。
- ConfigVersionGenerator：通过 Windows UI Automation 调用既有 EXE。
- SQLite：用户、会话、工作副本、发布单、步骤与审计。
- IntentSearchEngine：增量索引文本配置，调用可选的大模型中转站扩展查询并
  对候选排序，最终使用本地文件证据校验。

## 数据流

```mermaid
flowchart LR
    Browser[Vue Web] --> API[FastAPI]
    API --> Auth[Auth Service]
    API --> Release[Release Service]
    API --> Workspace[Workspace Manager]
    Release --> Workspace
    Workspace --> SVN[SVN CLI]
    Release --> Generator[ConfigResVersion Adapter]
    Auth --> DB[(SQLite)]
    Release --> DB
    Workspace --> DB
```

## 并发

- 一个工作副本对应一个进程内锁和一个跨进程文件锁。
- 同一工作副本的更新、保存、提交和回滚串行。
- 文件保存额外使用 sha256 乐观锁，防止覆盖外部修改。
- SQLite 使用 WAL；发布状态变更在事务内完成。
- 意图索引按文件大小和修改时间增量刷新，并使用临时文件原子替换缓存。

## 安全边界

- 路径必须解析到工作副本内部，且扩展名和大小符合白名单。
- SVN命令不经过 shell。
- 登录直接验证并复用 Windows SVN 凭据缓存，网页不接收密码。
- 数据库仅保存会话token哈希和用于审计的SVN用户名。
- 写请求同时要求会话、角色和 CSRF Token。
- 大模型 API Key 不写日志；服务器默认 Key 只读环境变量，账号 Key 加密入库。
- 历史版本恢复只产生本地修改，必须再次人工确认后才能通过现有提交接口提交。
