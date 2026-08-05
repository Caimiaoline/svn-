# SVN 配置发布工具

运行在 Windows 本机的 Web 工具，用于发现和管理多个 SVN 工作副本，完成配置文件
检索、编辑、版本对比、更新与提交。后端使用 FastAPI，前端使用 Vue 3。

## 主要功能

- 扫描本地固定磁盘，发现并分类多个 SVN 工作副本
- 支持选择工作副本根目录、内部子目录或项目集合目录
- 递归浏览和编辑 `.txt`、`.properties`、`.json`、`.xml` 等配置文件
- 保留原文件编码、BOM 和换行格式，并使用 SHA-256 防止并发覆盖
- 查看 SVN 状态、Diff、历史版本，执行更新、恢复和安全提交
- 跨工作副本检索配置，文档助手回答包含本地文件证据
- SQLite 本地数据、用户角色、CSRF 防护和操作审计
- PyInstaller Windows 发布构建

## 环境要求

- Windows 10/11
- Python 3.11+
- Node.js 20+
- 推荐安装 TortoiseSVN，并勾选命令行客户端组件

## 本地启动

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

cd frontend
npm install
npm run build
cd ..

.\.venv\Scripts\python.exe run_server.py
```

默认访问地址：<http://127.0.0.1:18765>

如需指定扫描目录或端口：

```powershell
$env:SVN_SCAN_ROOT="C:\LG"
$env:SVN_PORT="8000"
.\.venv\Scripts\python.exe run_server.py
```

## 文档助手配置

文档助手使用 OpenAI 兼容接口。启动前设置：

```powershell
$env:SVN_LLM_BASE_URL="https://relay.example/v1"
$env:SVN_LLM_API_KEY="your-api-key"
$env:SVN_LLM_MODEL="your-model"
$env:SVN_CHAT_MODEL="your-chat-model"
$env:SVN_CHAT_ADVANCED_MODEL="your-advanced-model"
```

不要把真实 API Key 写入源码、README、提交记录或公开发布包。

## 验证

```powershell
.\scripts\verify.ps1
```

验证内容包括 Ruff、Pytest、Vue TypeScript、Vitest、Vite 构建和 Playwright。

## Windows 打包

```powershell
.\scripts\build.ps1
```

输出目录为 `dist\svn-tool`。该构建不会嵌入文档助手 API Key，适合制作安全发布包：

```powershell
Compress-Archive -Path .\dist\svn-tool\* `
  -DestinationPath .\dist\svn-tool-windows.zip -Force
```

`build-trial.ps1` 会把当前环境中的模型凭据注入试用包，只能用于明确授权的内部试用，
禁止上传公开仓库或 GitHub Release。

## 项目结构

```text
app/                FastAPI 后端、SVN 服务和业务逻辑
frontend/           Vue 3 前端
migrations/         数据库迁移
scripts/            验证和打包脚本
tests/              Python 测试
docs/               产品、架构、部署和使用文档
run_server.py       本地及发布版启动入口
```

## 相关文档

- [产品说明](docs/product.md)
- [使用指南](docs/user-guide.md)
- [架构说明](docs/architecture.md)
- [部署说明](docs/deployment.md)
- [开发维护](docs/development.md)
- [测试报告](docs/test-report.md)
- [验收清单](docs/acceptance.md)

## 安全说明

- SVN 密码只保存在当前进程会话，或由 SVN/TortoiseSVN 自身缓存管理
- 文件操作限制在已登记的工作副本内
- 提交和回滚前应核对 Diff
- `dist/`、`data/`、环境变量文件和临时凭据模块均被 Git 忽略
