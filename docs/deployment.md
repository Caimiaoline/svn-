# 部署说明

## 开发运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd frontend
npm install
npm run build
cd ..
$env:SVN_SCAN_ROOT = "E:\"
.\.venv\Scripts\python.exe run_server.py
```

浏览器打开 <http://127.0.0.1:18765>。

## 发布包

```powershell
.\scripts\build.ps1
```

产物位于 `dist\svn-tool\`。目标电脑需要安装并配置 `svn.exe`，不需要
Python 或 Node.js。

## 内网共享

- 通过 `--host 0.0.0.0`开放前确认所有使用者都有独立SVN账号。
- 防火墙只允许测试网段访问。
- 推荐由 IIS/Nginx 提供 HTTPS 反向代理。
- 服务必须运行在拥有 E 盘工作副本和 SVN 凭据的 Windows 账号下。
- 只运行一个应用实例；工作副本锁可以防误并发，但不用于多机部署。

## 升级

1. 停止旧进程。
2. 备份 `data\svn-tool.db`。
3. 替换程序目录，保留 `data`。
4. 执行数据库迁移或启动新版本。
5. 运行健康检查并执行只读扫描。
