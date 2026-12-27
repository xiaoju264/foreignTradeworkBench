# 外贸单证工作台 V1.2.2

React + FastAPI 单证工作台，支持报价单（QT）、形式发票（PI）、销售合同（SC）、商业发票（CI）、装箱单（PL）和自定义单证。OCR 在服务端通过 RapidOCR 和 ONNX 模型运行。

V1.2.1 新增 10 套按单证用途独立设计的内置模板，完整调研依据和字段设计见 [外贸单证内置模板调研](docs/trade-document-layout-guidance.md)。

## 本机使用

双击「启动单证工作台.cmd」，或在项目目录执行：

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000
```

打开 [本机工作台](http://127.0.0.1:8000/) 后，默认载入杭州海湃演示数据或上次已保存的业务资料。修改后自动保存。订单信息中可以填写各类单证独立编号与日期、设置数字格式、生成编号；缺少编号时正式导出会自动尝试生成。

- 输入业务数据、导入照片或 Excel/PDF，核对识别结果后应用到表单。导入可追加或替换商品明细。
- 每份单证可分别选择语言、模板、日期及商品图片显示方式。商品描述可以独立维护多语言富文本。
- 预审会核对金额、币种、数量、包装、重量、原始金额和对照单证的商品明细，以 SKU 或唯一品名匹配。同一业务在不同交易阶段的数据差异提示人工核对。数字格式歧义会提示选择。
- Excel 草稿带有明显 DRAFT 标记。正式导出出现提醒或异常时需要复核并留下理由，严重异常需要管理员或审核员权限。
- 历史记录支持版本对比、恢复、回收站、导出文件复用及再次下载。
- 安全与备份内可设置登录账号、密码、双因素认证和角色管理，管理员可查看操作记录、生成加密备份。

本机开放访问模式仅适用于绑定 127.0.0.1 的个人电脑。设置管理员账号后，现有本机资料自动转入该账号。线上暂时允许直接进入访客工作台，每个浏览器有独立的访客资料空间；管理员可在「安全与备份」中主动登录。设置 Vercel 环境变量 `WORKBENCH_REQUIRE_LOGIN=1` 并重新部署可恢复强制登录。

## 开发与测试

Python 3.12、Node 22+、pnpm。安装依赖时需要联网。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt -r backend/requirements-ocr.txt
cd frontend
pnpm install --frozen-lockfile --ignore-scripts
pnpm build
cd ..
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

用户安装的 Check-Trade-Document-Consistency Skill 会在应用找到其脚本时被调用。应用本身包含独立的预审规则，云端没有安装 Skill 文件时仍可运行内置预审。若需云端同时运行原 Skill，可将有权部署的 Skill 文件随服务代码部署，并设置 TRADE_SKILL_DIR 指向该目录。

## Vercel 部署准备

V1.2 在本机通过测试，Vercel 的真实云端部署需配置外部服务和进行实测。Vercel Python Functions 不能作为持久化本地数据库和附件目录使用，因此采用以下结构。

| 组件 | 作用 |
| --- | --- |
| Vercel FastAPI + React | 同域名的网页、API、计算、OCR |
| PostgreSQL | 业务资料、模板、历史、账号、识别任务 |
| 私有 S3 兼容对象存储 | 附件、Logo、商品图片、Excel、加密备份 |
| 自有域名 | 在 Vercel 绑定，HTTPS 证书由平台处理 |

Vercel Hobby 的默认函数请求/响应大小限制为 4.5 MB，上传和大型文件下载使用短时签名地址；Python 函数的未压缩包大小上限为 500 MB。需要在云端验证实际 OCR 依赖包大小、内存及首次调用耗时。[Vercel Functions 限制](https://vercel.com/docs/functions/limitations)

部署顺序：

1. 本地 Git 仓库仅包含代码。创建私有 GitHub 仓库，再通过 Vercel 导入代码；项目根目录选择本仓库，Framework Preset 选择 FastAPI。也可安装 Vercel CLI 后部署。
2. 准备托管 PostgreSQL 和私有 S3 兼容存储，例如 Neon PostgreSQL 和 Cloudflare R2。实际免费额度、付款方式及使用条款以服务商当前账户和公示计划为准。
3. 在 Vercel 项目 Environment Variables 配置 DATABASE_URL、WORKBENCH_S3_BUCKET、WORKBENCH_S3_ENDPOINT、WORKBENCH_S3_REGION、WORKBENCH_S3_ACCESS_KEY、WORKBENCH_S3_SECRET_KEY、WORKBENCH_USERNAME 与 WORKBENCH_PASSWORD。首次管理员密码至少 12 位，之后可通过工作台修改。免登录期间仍可设置该密码，以便主动登录管理员账号。生产与预览应用应分别使用不同数据库/对象存储。
4. 对象存储需保持私有，设置允许正式访问域名从浏览器 PUT 上传、GET 读取所需对象的 CORS 规则，设置 incoming/ 临时上传对象过期策略。凭据只在服务端环境变量中保存。
5. 可配置 CRON_SECRET 和 WORKBENCH_BACKUP_PASSPHRASE 启用每日加密云端备份。部署配置每日 UTC 03:00 触发备份接口，经 Bearer 密钥验证；备份保存于私有 bucket 的 backups/ 路径。
6. 如需迁移本地数据，可以先在本地下载加密备份，在首次部署初始化之前，使用下面的云端恢复命令导入空数据库和私有对象存储；再部署应用。部署后测试登录、照片模板导入、图片预览、批量导出、附件隔离、函数冷启动后历史恢复、备份及下载。通过后绑定域名，按 Vercel 提示在阿里云 DNS 设置对应的解析记录。

云端恢复（先在本机额外安装根目录 requirements.txt 的云端依赖、配置数据库及对象存储环境变量，并设置备份密码）：

```powershell
.\.venv\Scripts\python.exe -m backend.backup E:\TradeDocumentBackups\your-backup.tdbackup .test-output/cloud-restore --restore --cloud
```

参考：[FastAPI 部署](https://vercel.com/docs/frameworks/backend/fastapi) · [Vercel 域名](https://vercel.com/docs/domains) · [Vercel Cron](https://vercel.com/docs/cron-jobs)

## 本地备份与恢复

打开「安全与备份」输入一条独立的加密备份密码，即可下载 .tdbackup。加密备份包含数据库、业务附件、图片和账号，不包含仍有效的登录会话。备份密码遗失后无法解密。

若需本地自动日备份，在启动应用前配置 WORKBENCH_BACKUP_PASSPHRASE（至少 12 位）和 WORKBENCH_BACKUP_DIR（数据目录之外）。工作台运行期间会每日生成一份加密备份；未开机时不会执行。

手动加密备份或恢复至空目录：

```powershell
# 设置 WORKBENCH_BACKUP_PASSPHRASE 环境变量为备份密码后执行
.\.venv\Scripts\python.exe -m backend.backup local-data E:\TradeDocumentBackups --encrypted
.\.venv\Scripts\python.exe -m backend.backup E:\TradeDocumentBackups\your-backup.tdbackup E:\TradeDocumentRestore --restore
```

恢复会校验备份加密完整性和附件哈希。先恢复到独立目录检查，确认后再用该目录运行工作台。保留原数据目录及独立的备份副本。

旧版 SQLite 原样备份命令仍可使用：

```powershell
.\.venv\Scripts\python.exe -m backend.backup local-data E:\TradeDocumentBackups
```

如需改用服务器自托管，仓库仍提供 Docker Compose 与 Caddy 配置；配置真实域名和管理员初始密码后，使用 Docker 持久化卷运行。
