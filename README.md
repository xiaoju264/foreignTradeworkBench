# 外贸单证工作台 V1.0

基于 React、FastAPI、SQLite 和免费的 PaddleOCR 系列 ONNX 模型实现的外贸制单应用。

## 在这台 Windows 电脑使用

双击 `启动单证工作台.cmd`，浏览器将打开 http://127.0.0.1:8000/ 。也可以在项目目录运行 `.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000`。

首次打开可以点击「载入示例」，查看客户、商品、包装信息产生的 CI、PI 和 PL。通过模板库导入样板、编辑单元格并绑定业务字段。左侧录入后右侧即时预览。点击「导入资料」可选择文件或粘贴文本，识别结果由用户确认后填入。

单证预审比较当前资料和导入的第三方单证。金额、数量、重量及其他规则检查在应用内执行，程序会在可找到已安装的 `check-trade-document-consistency` 时调用该 Skill 的脚本。存在严重问题时可导出草稿，或记录人工确认理由。正式和草稿导出均为可编辑的 XLSX 文件。

## 开发环境配置

Python 3.12、Node 22+、pnpm。安装时需要联网获取免费的软件依赖。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt -r backend/requirements-ocr.txt
cd frontend
pnpm install --ignore-scripts
node node_modules/typescript/bin/tsc --noEmit
node node_modules/vite/bin/vite.js build
cd ..
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

如果使用 Codex 自带 Python，请以其完整解释器路径创建虚拟环境。OCR 采用 RapidOCR 的 PaddleOCR ONNX 模型，运行在 CPU 上，已安装模型随库加载。图片还原版式依据识别的文字空间位置重建，可在模板编辑器调整字段、行列和合并。

## 正式服务器与独立域名

在 Linux 云服务器安装 Docker 和 Docker Compose。将项目部署到服务器，将自有域名 A 记录解析到服务器公网 IP，确保 80、443 端口可达。

将 `.env.example` 复制为 `.env`，填写真实域名及一条唯一的长密码（至少 12 位），再执行 `docker compose up -d --build`。Caddy 自动申请 HTTPS 证书，账号登录后访问工作台。应用及数据库仅在 Docker 网络内运行，业务文件保存于持久化卷。大陆节点按接入商要求办理备案后开放访问。

若需要在服务器调用已安装 Skill 的原始脚本，将合法获取的 Skill 目录复制至服务数据目录的 `skill/` 下，使脚本位于 `/data/skill/scripts/check_trade_documents.py`。应用内置的规则预审也可独立运行。

## 备份和恢复

本地数据位于 `local-data`（正式服务为 `/data`）。运行 `python -m backend.backup local-data E:\TradeDocumentBackups` 创建一致性数据库及附件备份。定期将备份同步到经过授权的独立存储位置。恢复前停止服务，并在保留现有备份的情况下将选定备份中的数据库和附件恢复到数据目录。
