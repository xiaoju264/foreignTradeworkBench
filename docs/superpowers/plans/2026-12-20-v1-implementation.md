# 外贸单证工作台 V1 实施计划

**目标**　按已确认的 V1 技术方案建立可运行的制单应用。

**架构**　React + FastAPI，SQLite 持久化。模板统一渲染为预览模型和 XLSX，OCR 自部署。

**规格**　[2026-12-20 技术方案](../specs/2026-12-20-trade-document-workbench-design.md)。

| 任务 | 文件/职责 | 功能验收 |
|---|---|---|
| 1 | `backend/domain.py`、`backend/templates.py`、`backend/workbook.py` | Decimal 算术、PI/CI/PL、明细自动扩展、XLSX 类型/格式与预览匹配 |
| 2 | `backend/storage.py`、`backend/app.py`、`frontend/src/` | 业务草稿、版本冲突、模板保存、实时预览、Excel 导出、历史记录 |
| 3 | `backend/intake.py` | Excel/PDF/DOCX 提取、照片 OCR、原文及字段候选、图像和 Excel 模板导入 |
| 4 | `backend/audit.py`、前端预审面板 | 规则预审、现有 Skill 脚本适配、外部单证字段核对 |
| 5 | `Dockerfile`、`compose.yml`、`Caddyfile`、启动脚本 | 自有域名 HTTPS、认证、持久化、备份、安全配置及操作说明 |

每项先编写可执行的业务验收用例并观察其失败，再完成实现与回归。最后使用浏览器验证完整制单入口，真实读取导出的 Excel，验证 OCR 引擎的可用性和识别样例，并明确真实样张尚需验收的项目。

当前目录从空项目开始，数据库单实例采用 Python 标准库 sqlite3 和显式版本兼容，降低运行依赖。第三方依赖通过项目环境安装。实际云服务器和域名绑定待用户提供已选资源后部署。

实现选型调整：使用 RapidOCR + ONNX Runtime CPU 运行免费的 PaddleOCR 派生模型，避免安装体积更大的完整 PaddlePaddle 框架，有利于 Windows 与 Linux 自部署。表格和模板布局通过 OCR 坐标及可编辑网格重建。真实单证上的还原、识别精度仍需样张验收。

## 本地实施与验证结果（2026-12-20）

- 前端 TypeScript 类型检查、Vite 生产构建均通过。
- 后端 15 项测试通过，覆盖计算、版本及归档、模板导入、图片坐标映射、原生 XLSX、本地真实 OCR、登录与导出接口。
- Chrome 无头浏览器实际流程通过，覆盖数量修改与实时预览、预审、Excel 下载、模板编辑、图片 OCR 入表、照片模板字段替换及历史记录。
- 对实际下载的 XLSX 重新读取，确认商品编号及 2,556.00 的合计值正确。
- 独立代码审查提出的版本快照、批量导出、金额模板绑定、高精度单价、预审合并和草稿保存问题已更新实现，回归测试通过。
- V1 实现可在 Windows 本机运行，包含 Docker Compose 与 HTTPS 反向代理部署配置。正式云环境尚待域名、服务器资源和部署验收；纸质照片、真实业务样板的准确率与版式保真尚需用户可脱敏样张验证。
