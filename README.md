# 智学网 API 逆向分析

对智学网（`www.zhixue.com`）Web API 的逆向分析成果，参考了开源库 [anwenhu/zhixuewang-python](https://github.com/anwenhu/zhixuewang-python)，并用真实登录态（家长账号）对线上接口做了实测。

## 目录结构

```
zhixuewangapi/
├─ docs/
│  └─ API.md                # ★ 完整接口文档（认证机制、家长端实测接口、学生/教师端接口、登录流程、差异说明）
├─ tools/
│  ├─ zxw.py                # ★ 可复用 Python 客户端 + 命令行（依赖仅 requests）
│  └─ probe.py              # 接口探测脚本：给定 cookie 自动识别角色并批量探测，原始响应存 captures/
├─ examples/
│  └─ parent_dump.py        # 示例：导出成绩单 / 错题 / 生成试题解析链接
├─ reference/
│  └─ zhixuewang-python/    # 参考仓库（v1.5.1）
├─ recon/                   # 前端静态资源分析产物（登录页 JS、各微前端 bundle、提取的接口路径列表）
│  └─ js/endpoints.txt
├─ captures/                # probe.py 抓到的原始响应（含个人数据，勿外传）
├─ cookie.txt               # 本地登录凭据（勿外传）
└─ .venv/                   # 项目虚拟环境（requests）
```

## 快速开始

```bash
# 1. 准备 cookie.txt：浏览器登录 www.zhixue.com 后，F12 → Network → 任意请求 → Copy as cURL，粘贴进 cookie.txt

# 2. 确认登录态与角色
.venv/Scripts/python tools/zxw.py whoami

# 3. 列出当前学年考试
.venv/Scripts/python tools/zxw.py exams

# 4. 查看最新考试成绩单
.venv/Scripts/python tools/zxw.py report latest

# 5. 查看某科逐题得分
.venv/Scripts/python tools/zxw.py subject latest <paperId>

# 6. 生成“试题解析(学情分析)”页面链接
.venv/Scripts/python tools/zxw.py transcript latest <paperId> <subjectCode>

# 探测全部接口（原始响应保存到 captures/<时间>/）
.venv/Scripts/python tools/probe.py --cookie-file cookie.txt
```

## 核心结论（摘要）

- **鉴权三件套**：Cookie（JSESSIONID / tlsysSessionId 等）+ 签名头（`authguid`、`authtimestamp`、`authtoken = md5(guid + ts + "iflytek!@#123student")`）+ `XToken`（JWT，24h 有效，来自 `/container/app/token/getToken` 或 `/addon/error/book/index`）。
- **家长端新版报告链路**：`getUserInfo` → `academicYear` → `getUserExamList` → `getReportMain` → `checksheet` / `getLostTopicAndAnalysis` / `getAnchorReport` / `getExamPointsAndScoringAbility` / `getLevelTrend` / `getSubjectDiagnosis` → `transcript/analysis/main`（HTML，需 `token` + 8 位 `nonce`）。
- 详细字段、参数、错误码与未实测的学生/教师接口见 [`docs/API.md`](docs/API.md)。

## 注意事项

- `cookie.txt`、`captures/` 含登录凭据与个人成绩信息，请勿提交或分享。
- 请求频率保持克制；接口仅用于本人有权访问的账号数据。
- 登录页/接口会随版本迭代变化（本次分析基于 2026-12-15 的线上版本）。
