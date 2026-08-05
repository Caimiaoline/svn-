# 开发维护

## 目录

- `app/`：FastAPI、SVN、发布、认证、模板与版本工具。
- `frontend/`：Vue 3 + TypeScript。
- `tests/`：后端单元和本地 SVN 集成测试。
- `migrations/`：Alembic 数据库迁移。
- `scripts/`：验证和打包脚本。
- `docs/`：产品、架构、验收、部署和使用文档。

## 一键验证

```powershell
.\scripts\verify.ps1
```

该脚本依次执行 Ruff、Pytest、Vue类型检查、Vitest和生产构建。

## 扩展模板

模板必须提供：

1. `matches(path, content)`；
2. `parse(content)`；
3. `apply(content, values)`。

序列化必须保留注释、编码和换行。保存仍由 `SvnService.write_file`
完成，不允许模板直接写磁盘。

## 扩展外部工具

外部工具适配器必须记录执行前后 SVN 状态，设置超时，不得自动提交。
真实 EXE 测试只能在干净工作副本中执行。

## 数据库

模型变更后生成 Alembic revision，并同时提供升级与降级路径。不要手工修改
生产数据库。
