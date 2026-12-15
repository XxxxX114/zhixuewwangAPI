# 智学网 API 逆向文档

> 分析日期：2026-12-15
> 实测账号：`role=parent`（家长账号）
> 来源：① 参考库 `reference/zhixuewang-python`（v1.5.1）；② 线上前端静态资源分析（`recon/`）；③ 携带真实登录 Cookie 的实测抓包（`captures/`）
> 标注约定：✅ = 线上实测通过；🔍 = 来自参考库/前端代码，未用对应角色实测

---

## 0. 域名与基础信息

| 域名 | 用途 |
|---|---|
| `https://www.zhixue.com` | 主站，容器页、账号、`/zhixuebao/*` 报告接口、旧版学生接口 |
| `https://ali-bg.zhixue.com` | 新版报告前端的“报告路由 host”（由 `getReportCloudRoutingHostByUserId` 返回），`zhixuebao/report` 等接口在两个 host 上均可访问 |
| `https://mhw.zhixue.com` | 作业（Homework）服务 |
| `https://pt-ali-bj-re.zhixue.com` | 阅卷进度（教师） |
| `https://static.zhixue.com` | 前端静态资源（JS/CSS） |
| `https://sso.zhixue.com/sso_alpha/` | CAS/SSO |
| `https://open.changyan.com/sso/ac` | 登录首跳 SSO（`open.changyan.com/sso/login`） |
| `https://open.changyan.com` | 畅言账号 SSO |

> 请求建议：桌面 Chrome UA；`Referer: https://www.zhixue.com/`；`Content-Type: application/x-www-form-urlencoded` 用于 POST（新版前端全部用 GET，POST 参数体为表单）。
> 前端请求库对 `t` 参数会自动追加当前毫秒时间戳（如 `?t=1797347343`），多数接口可省略。

---

## 1. 认证机制

### 1.1 Cookie（登录态）

浏览器已登录 `www.zhixue.com` 后，请求头 `Cookie` 中以下字段用于维持会话（以实测为例）：

| Cookie | 说明 |
|---|---|
| `JSESSIONID` | 服务端会话 ID（请求里可能出现两个，域名/路径不同，都会带上） |
| `tlsysSessionId` | 新版容器会话 ID（UUID） |
| `deviceId` | 设备 ID |
| `ui` | 用户 ID（数字） |
| `help_role` | 角色，如 `parent` |
| `lui` | 登录用户信息（URL 编码） |
| `pc_client`, `isJump` | 登录流程标记 |
| `loginUserName` | （学生侧）登录名；参考库用 `uname = base64(loginUserName)` 补充 |
| `uname` | 参考库写入的 base64 用户名 |

可直接从浏览器 DevTools → Network → 任意请求 → Copy as cURL 获取整串 Cookie。

### 1.2 登录态探测

```
GET /loginState/
→ 未登录: {"result":"fall","casUrl":"https://sso.zhixue.com/sso_alpha/","serviceUrl":"https://www.zhixue.com:443/ssoservice.jsp"}
→ 已登录: {"result":"success", ...}
```

```
GET /container/getCurrentUser
→ {"errorCode":200,"errorInfo":"操作成功","result":{
     "id":"<账号id>","loginName":"<登录名>","name":"<姓名>",
     "role":"student|teacher|parent","isAdmin":false,"mobile":"...","avatar":null}}
→ 未登录: {"errorCode":-200,"errorInfo":"操作失败","result":null}
```

### 1.3 XToken（JWT）

所有需要鉴权的接口除签名头外，还必须在请求头携带 `XToken`（一个 JWT，HS256，payload 含 `uid`、`iat`、`exp`，有效期 **24 小时**）。

获取方式（二选一，返回同一个令牌）：

```
GET /container/app/token/getToken      （需带 1.4 的签名头，无需旧 XToken）
GET /addon/error/book/index            （新版家长报告前端使用；需带签名头）
→ {"errorCode":0,"errorInfo":"操作成功","result":"eyJ0eXAiOiJKV1Qi...","success":true}

JWT payload 示例: {"uid":"235c5a2f28da17df67f6b73066148f6089518b6","exp":1797434284,"iat":1797347884}
→ iat = 签发时间, exp = iat + 86400
```

未带 / 过期：

```
→ {"errorCode":3002,"errorInfo":"未登录或登录失效","result":"","success":false}
```

前端缓存 XToken 72 分钟（`expireTime = Date.now() + 7200000`），参考库缓存 600 秒。建议按 `exp - 300s` 刷新。

### 1.4 请求签名头（每个鉴权请求必带）

```
authbizcode:  "0001"
authguid:     str(uuid4())                       # 每次请求随机
authtimestamp: str(int(time()*1000) - 时钟偏差)    # 毫秒时间戳字符串
authtoken:    md5(authguid + authtimestamp + "iflytek!@#123student")
XToken:       <上一步获取的 JWT>
```

- 盐值 `iflytek!@#123student` 来自前端 `app.js` 中 `new k("0001","iflytek!@#123student", T).make()`，与参考库 `student.py::get_auth_header` 完全一致。
- `authtoken` 密钥与时间相关（秒级时间戳会被服务端校验，太快/太慢会失败）。

### 1.5 时钟偏差处理（9801）

若本地时间与服务端差距较大，接口返回：

```json
{"errorCode": 9801, "result": [{"systime": 1797348000000, ...}], ...}
```

处理：`时间偏移 T = now_ms - systime`，后续 `authtimestamp` 使用 `now_ms - T` 重试（新版前端 `app.js` 的逻辑）。

### 1.6 报告路由（可选）

新版报告前端（`activitystudy/web-report`）在请求 `zhixuebao/zhixuebao`、`zhixuebao/base`、`zhixuebao/report` 前缀的接口前，会先取路由 host：

```
GET /routingconfig/reportRoutingConfig/getReportCloudRoutingHostByUserId?token=<XToken>&userId=<userId>&t=<ms>
→ {"code":200,"data":{"businessModule":"default","host":"https://ali-bg.zhixue.com","name":"智学网报告阿里云环境","tag":"aliyun_report"},"msg":"操作成功"}
```
然后把 axios `baseURL` 切到 `data.host`，并附加请求头 `role`、`token`。实测该 host 与 `www.zhixue.com` 返回一致。

### 1.7 通用响应格式与错误码

- 容器类接口：`{"errorCode": 200, "errorInfo": "操作成功", "result": ...}`
- `zhixuebao` 接口：`{"errorCode": 0, "errorInfo": "操作成功", "result": ...}`
- 部分接口直接返回 `{"result": ...}` 或非 JSON（HTML）。

| errorCode | 含义（实测/前端代码） |
|---|---|
| `0` / `200` | 成功 |
| `1111` | 没有权限访问（当前账号/学校/VIP 未开放该模块） |
| `3001` | 未登录 / 登录失效（前端跳登录页） |
| `3002` | 未登录或登录失效（getToken 接口） |
| `40217` | 暂时未收集到试题信息，无法查看 |
| `50001` | 您未绑定孩子（家长账号未绑定学生） |
| `9801` | 时钟偏差（见 1.5） |
| `-200` | 操作失败（未登录访问 getCurrentUser） |
| `-3` | 必传参数缺失 |
| `1` | 非法参数 |
| `-1` | 未知错误 |

---

## 2. 家长端接口（✅ 全部实测，2026-12-15）

> 以下所有接口除特别注明外，都需要 **Cookie + 1.4 签名头 + XToken**。
> `startSchoolYear` / `endSchoolYear` 取 `academicYear` 接口返回的 `beginTime` / `endTime`（**毫秒字符串**，如 `"1786723200000"`），不是年份数字。

### 2.1 账号与学年

| # | 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|---|
| 1 | GET | `/zhixuebao/base/common/getUserInfo` | — | 家长账号信息与当前绑定的孩子 |
| 2 | GET | `/zhixuebao/base/common/academicYear` | — | 学年列表（最新在前） |
| 3 | GET | `/zhixuebao/report/exam/reportList/baseInfo` | — | 报告基础配置：VIP 等级、学科码表、tab 配置 |

**1) getUserInfo** 响应 `result`：
```json
{"curChildId":"1500000100439335668","userId":"<家长id>","userType":"PARENT",
 "vipLevel":0,"simpleVip":false,"simpleAndNormalVip":false,"vipIntroArea":"A","secUserName":"<孩子姓名>"}
```

**2) academicYear** 响应 `result`（数组）：
```json
[{"name":"2026-2027学年","code":"2026-2027","beginTime":"1786723200000","endTime":"1801756799000"},
 {"name":"2025-2026学年","code":"2025-2026","beginTime":"1755705600000","endTime":"1786723199000"}, ...]
```

**3) reportList/baseInfo** 响应 `result`：
```json
{"vipLevel":0,"isVIP":false,"zxbWebviewUrl":"/activitystudy","isSupportHomework":true,
 "hwReportBaseInfo":{"subjectList":[{"code":"","name":"全科"},{"code":"01","name":"语文"},{"code":"02","name":"数学"},
   {"code":"03","name":"英语"},{"code":"05","name":"物理"},{"code":"06","name":"化学"},{"code":"12","name":"历史"},
   {"code":"13","name":"生物学"},{"code":"14","name":"地理"},{"code":"27","name":"政治"}, ...]},
 "tabConfigs":[{"tag":"成绩分析","url":"/activitystudy/app/web-report/"},{"tag":"学习中心","url":"/learningresource/"}]}
```

### 2.2 考试列表与最新考试

| # | 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|---|
| 4 | GET | `/zhixuebao/report/exam/getUserExamList` | `pageIndex,pageSize,reportType,startSchoolYear,endSchoolYear,actualPosition,searchName` | 考试列表（分页） |
| 5 | GET | `/zhixuebao/report/getPageExamList` | 同上 | 与 #4 返回内容一致（字段名 `examInfoList` vs `examList`） |
| 6 | GET | `/zhixuebao/report/getRecentExamInfo` | `startSchoolYear,endSchoolYear` | 最新考试信息 |
| 7 | GET | `/zhixuebao/report/exam/getRecentExam` | `startSchoolYear,endSchoolYear` | 与 #6 响应**完全相同**（参考库同款） |

**#4 getUserExamList** 响应 `result`：
```json
{"examList":[{"examId":"<uuid>","examName":"高一年级第二次诊断性考试","examCreateDateTime":1796227200000,
   "examType":"monthlyExam","final":true,"isFinal":true,"hasExamReport":false,"homeWork":false,
   "newType":false,"score":0.0,"standardTotalScore":0,"threeOrX":false,"sign":false,
   "showExportOfflineReport":false,"showHomeWorkAnalysis":false}],
 "pagination":{"actualPosition":0,"pageIndex":2,"pageSize":10},
 "hasNextPage":true}
```
- `pagination.actualPosition` 用作下一页的 `actualPosition` 参数。
- 实测 `searchName` 为空字符串即可；`reportType="exam"`。
- `examType` 取值示例：`monthlyExam`（月考）、`weeklyExam`（周测）。

**#6 getRecentExamInfo / #7 getRecentExam** 响应 `result`：
```json
{"gradeCode":"10",
 "examInfo":{"examId":"...","examName":"...","examCreateDateTime":1796700948000,"examType":"monthlyExam",
   "score":0.0,"standardTotalScore":0,"threeOrX":false,"newType":false,"final":true,"isFinal":true,
   "hasExamReport":false,"homeWork":false,"sign":false,"showExportOfflineReport":false,"showHomeWorkAnalysis":false,
   "highestSubject":"...",
   "customForbidDTO":{"forbid_Class_AvgScore":false,"forbid_Class_Rank":false,"forbid_Grade_Rank":false,
      "forbid_Origin_Paper":false,"forbid_Score_PK":false,"forbid_Union_Rank":false,
      "show_Score_Distribution":false,"show_UserLevel":false,"show_WrongTopic_Training":false, ...},
   "subjectScores":[{"subjectCode":"01","subjectName":"语文","topicSetId":"6032ef1f-...",
      "publishTime":1796700833653,"beSubSubject":false,"complain":false}, ...]}}
```
> `subjectScores[].topicSetId` 即该科试卷 ID（`paperId`）。

### 2.3 成绩单（全科报告）

| # | 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|---|
| 8 | GET | `/zhixuebao/report/exam/getReportMain` | `examId` | 全科成绩单：各科分数、满分、paperId、总分 |
| 9 | GET | `/zhixuebao/report/common/getModules` | `examId`, `tag=ZXB_REPORT_EXAM` 或 `ZXB_REPORT_PAPER`, `reportTag=ZXB_NEW_REPORT`, 单科时加 `paperId` | 报告可用模块列表 |
| 10 | GET | `/zhixuebao/report/common/config` | `examId`,`subjectCode`,`tag=report_addition`,`group=POCKET` | 附加模块开关（如 `question_analysis` 试题解析按钮） |
| 11 | GET | `/zhixuebao/report/exam/getExamData` | `examId` | 各科 `topicSetId` 与 `publishTime` |
| 12 | GET | `/zhixuebao/report/exam/getSubjectDiagnosis` | `examId` | 发挥水平学科诊断 |
| 13 | GET | `/zhixuebao/report/exam/getLevelTrend` | `examId,pageIndex,pageSize,startSchoolYear,endSchoolYear` | 近 N 次成绩变化（等级/趋势） |
| 14 | GET | `/zhixuebao/report/exam/getThreePlusXData` | `examId` | 3+X 报告（无数据时仅 `{"title":"3+X报告"}`） |
| 15 | GET | `/zhixuebao/report/exam/getThreePlusXLevelData` | `examId` | 同上 |

**#8 getReportMain** 响应 `result`：
```json
{"showAnalysis":true,"showDownload":false,"examTypeCode":"monthlyExam",
 "paperList":[{"paperId":"<uuid>","paperName":"...(语文)","subjectCode":"01","subjectName":"语文","title":"语文",
    "userScore":89.0,"standardScore":150.0,"scoringModel":0,"isSinglePublish":true,
    "beSubSubject":false,"beVipExp":false}, ...],
 "totalScore":{"examId":"...","examName":"...","examinationType":1,"isSinglePublish":true,
    "standardScore":1050.0,"userScore":605.0,"subjectName":"总分","title":"全科"},
 "title":"...","showScoreLv":...}
```
- `paperList[].paperId` 后面所有单科接口都要用。
- `totalScore` 仅在总分已发布时存在。

**#9 getModules** 响应 `result`（数组）：`[{"code":"completeReportMain","name":"...","title":"成绩单","desc":"...","status":1,"pkgs":[0]}, ...]`

**#10 config** 响应 `result`（数组）：`[{"code":"question_analysis","name":"试题解析","title":"【单科报告-查看试题解析按钮】","status":1,...}, ...]`

**#11 getExamData** 响应 `result`：
```json
{"subjects":[{"subjectCode":"02","subjectName":"数学","topicSetId":"<paperId>","publishTime":1796700846502,
   "beSubSubject":false,"complain":false}, ...]}
```

**#12 subjectDiagnosis** 响应 `result`：
```json
{"chartName":"发挥水平学科诊断","title":"","subtitle":"","tips":"...","subTips":"...",
 "list":[{"subjectCode":"02","subjectName":"数学","avgRank":50.0,"myRank":16.7,"rationalRank":16.7,
   "showGradeSecondary":false,"tag":{"code":"1","name":"偏科"}} , ...]}
```
（`myRank` 为百分位 0~100；`tag` 可选：`偏科` / `很赞` 等）

**#13 getLevelTrend** 响应（注意顶层没有 errorCode，直接 `{"result":{...}}`）：
```json
{"result":{"scoreLevelType":"score","chartName":"近五次成绩变化","examinationType":1,
  "levelList":[{"lowBound":85,"upperBound":100,"name":"A等"}, ...],
  "list":[{"tag":"...","title":"...","totalNum":60,"statTotalNum":60,"levelList":[...],
     "dataList":[...],"improveBar":...,"trendImage":"..."}]}}
```

### 2.4 单科报告：得分详情、错题解析、知识点

| # | 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|---|
| 16 | GET | `/zhixuebao/report/checksheet/` | `examId,paperId` | 答题卡与逐题得分（核心） |
| 17 | GET | `/zhixuebao/report/paper/getLostTopicAndAnalysis` | `examId,paperId` | 错题解析（题目、答案、解析 HTML） |
| 18 | GET | `/zhixuebao/report/paper/getAnchorReport` | `examId,paperId,subjectCode` | 错题知识点汇总（可练习知识点） |
| 19 | GET | `/zhixuebao/report/paper/getExamPointsAndScoringAbility` | `paperId` | 知识点及掌握程度 |
| 20 | GET | `/zhixuebao/report/paper/getLevelTrend` | `examId,paperId,pageIndex,pageSize,startSchoolYear,endSchoolYear` | 单科近 N 次等级/成绩趋势 |
| 21 | GET | `/zhixuebao/report/paper/getBestAnswer` | `examId,paperId,subjectCode,topicId,topicNumberList`（JSON 数组字符串，如 `[2]`） | 学霸答案图片 |
| 22 | GET | `/zhixuebao/zhixuebao/transcript/analysis/main/` | `examId,paperId,subjectCode,classId=undefined,token=<XToken>,startSchoolYear,endSchoolYear,nonce=<8位随机数>` | 学情分析（试题解析）**HTML 页面**，见 §2.6 |

**#16 checksheet** 响应 `result`（约 30KB）：
```json
{"score":89.0,"standardScore":150.0,"currentUserId":"<孩子id>","scoreMode":"0",
 "showUserScore":true,"showSingleTopicScore":true,"showSingleCorrectTag":true,
 "forbidAnnotation":false,"tScoreTitle":"","tScoreDesc":"","examType":"monthlyExam",
 "markingTopicDetail":"{\"1\":\"1\",\"2\":\"2\",...}",   // 展示题号 -> 实际题号 映射
 "sheetImages":"[\"https://zhixue-sc.oss-cn-hangzhou.aliyuncs.com/...jpg?Expires=...\"]",  // 答题卡原图
 "cutBlockDetail":"[{\"cutBlocks\":[{\"id\":...,\"dispTopic\":\"13(1)\",\"coordinate\":\"...\",\"position\":\"...\"}]}]",
 "stepDatas":[],
 "isRelatedTopic":false,
 "sheetDatas":"<JSON字符串>"}
```
`sheetDatas` 解析后（`json.loads`）：
```json
{"answerSheetLocationDTO":{...答题卡版面坐标...},
 "userAnswerRecordDTO":{
    "userId":"<孩子id>","topicSetId":"<paperId>","recogAbCard":...,
    "answerSheetImgs":[...],
    "answerRecordDetails":[
       {"topicNumber":1,"dispTitle":"1","answer":"D","answerType":"s01Text",
        "isCorrect":false,"score":0.0,"standardScore":3.0,
        "subjectCode":"01","topicTypeId":"00","smallTopicSort":1,"isCandidate":false}
       // 主观题会带 subTopics[]，内含 subTopicIndex、score、teacherMarkingRecords[]
    ]},
 "sections":[...], "url":"...", "pageSheetIndex":..., "widthMM2PX":..., "heightMM2PX":...}
```
- 实测语文 23 道 `answerRecordDetails`，含客观题与主观题。
- `markingTopicDetail` 为 JSON 字符串；`sheetImages` 也是 JSON 字符串数组。

**#17 lostTopicAndAnalysis** 响应 `result`：
```json
{"title":"错题解析","subtitle":"重视丢分原因，期待你更优秀",
 "forbidMap":{"forbidMyAnswer":false,"forbidBestAnswer":false},
 "wrongTopicAnalysis":{"tag":"丢分试题解析",
   "topicList":[{
     "topicId":"98aa76f1-...","topicNumber":"2","disTitleNumber":"2",
     "paperId":"<paperId>","paperName":"...(数学)","subjectCode":..., "topicSourcePaperName":"...",
     "contentHtml":"<div><p>题目 HTML</p></div>",
     "content":"{...}",                 // 原始内容 JSON 字符串
     "analysisHtml":"<div>解析 HTML（含 MathType 公式图片）</div>",
     "answerHtml":"D", "standardAnswer":"https://.../xxx.png",   // 标准答案（图片 URL）
     "userAnswer":"B", "userScoreRate":"0.0", "score":"0.0", "standardScore":"5.0",
     "classScoreRate":"0.183", "beCorrect":"False", "answerType":"s01Text",
     "difficultyValue":"3", "hasSmallTopics":"False", "topicType":"00", "topicVersion":"0",
     "isCandidate":false, "topicImgUrl":"https://...","topicAnalysisImgUrl":"https://...",
     "relatedKnowledgeGroups":"[...]",
     "topicScoreDTOs":"[{'dispTitle':'2','isCandidate':False,'score':0.0,'standScore':5.0,'topicNumber':2}]"
   }, ...]}}
```
- 有些科目/试卷会返回 `{"errorCode":40217,"errorInfo":"暂时未收集到试题信息,无法查看","result":""}`（实测语文即如此）。
- 该结构即参考库 `get_errorbook()` 的解析目标。

**#18 anchorReport** 响应 `result`：
```json
{"list":[{"id":"1018;1039;...","name":"常用数集与点集;交集运算;...","subjectCode":"02","subjectName":"数学",
  "beAnchor":false,"canPractise":true,
  "errTopics":[{"disTitleNumber":"2","sort":"2","clazzAvgRatio":18.3}, ...]}, ...]}
```

**#19 examPoints** 响应 `result`：
```json
{"columnNames":{"firstColumnName":"知识点","secondColumnName":"知识点权重","thirdColumnName":"我的掌握程度"},
 "dataList":[{"id":"1030","name":"集合的子集、真子集及其个数","score":"0.03","myScoreAbility":100.0,
   "color":{"code":"3","name":"blue"}}, ...]}
```

**#21 bestAnswer** 响应 `result`：有数据时为 `{"bestAnswers":[...]}`，当前试卷该题无学霸答案时为 `""`。缺参数会 HTTP 400。

### 2.5 权限受限（返回 `{"errorCode":1111,"errorInfo":"没有权限访问","result":""}`）

以下接口在实测家长账号 + 当前学校/VIP(0) 配置下均返回 1111；在 `www.zhixue.com` 与 `ali-bg.zhixue.com` 结果相同。接口本身有效，能否返回数据取决于学校报告设置 / 账号权限 / VIP：

| 分类 | 路径 | 参数 |
|---|---|---|
| 单科 | `/zhixuebao/report/paper/getChangeTrend` | `examId,paperId,pageIndex,pageSize` |
| 单科 | `/zhixuebao/report/paper/getScoreDistribution` | `examId,paperId` |
| 单科 | `/zhixuebao/report/paper/getScoreGap` | `examId,paperId` |
| 单科 | `/zhixuebao/report/paper/getLevelGap` | `examId,paperId` |
| 单科 | `/zhixuebao/report/paper/getIntelligentWriteAbility` | `examId,paperId` |
| 全科 | `/zhixuebao/report/exam/getChangeTrend` | `examId,pageIndex,pageSize` |
| 全科 | `/zhixuebao/report/exam/getScoreDistribution` | `examId` |
| 全科 | `/zhixuebao/report/exam/getScoreGap` | `examId` |
| 全科 | `/zhixuebao/report/exam/getLevelGap` | `examId` |
| 全科 | `/zhixuebao/report/exam/getStudyStrategy` | `examId` |
| 全科 | `/zhixuebao/report/exam/getConclusion` | `examId,startSchoolYear,endSchoolYear` |
| 全科 | `/zhixuebao/report/exam/getScoreContrast` | `examId` |

### 2.6 学情分析 / 试题解析 HTML 页面（`transcript/analysis/main`）

用户在浏览器中打开的是这个页面（返回 **HTML**，不是 JSON）：

```
GET /zhixuebao/zhixuebao/transcript/analysis/main/
    ?subjectCode=02
    &classId=undefined
    &paperId=73d3d6e1-2ef8-4f3f-9073-07edb7203ce4
    &examId=66037833-af1d-4067-8a1c-8baea03f710c
    &token=<XToken JWT>
    &startSchoolYear=1786723200000
    &endSchoolYear=1801756799000
    &nonce=81461975
Accept: text/html,application/xhtml+xml,...
```
- `token` 即 XToken（JWT）；`nonce` 为 8 位随机数字（前端 `addSafeParma()` 生成：`Math.floor(10*Math.random())` 拼 8 次）。
- 页面源码内嵌大量 `var xxx = ...` JS 变量（`userExamDataList`、`hisQueParseDetail`、`disptitleSujectMap`、`role`、`currentRealStudent` 等），约 67KB。实测返回 HTTP 200。
- 该页面还会加载 `/zhixuebao/sso.js` 与 `/zhixuebao/public/401041/...` 下的静态 JS。

### 2.7 家长账号可用的旧版（参考库风格）接口

参考库 `ParentAccount` 继承自 `StudentAccount`，实测下列签名头 + XToken 修正后在家长账号下可用：

| 路径 | 参数 | 实测 |
|---|---|---|
| `/zhixuebao/report/exam/getUserExamList` | `pageIndex,pageSize,startSchoolYear,endSchoolYear` | ✅ 0 |
| `/zhixuebao/report/exam/getRecentExam` | `startSchoolYear,endSchoolYear` | ✅ 0 |
| `/zhixuebao/report/exam/getReportMain` | `examId` | ✅ 0 |
| `/zhixuebao/report/checksheet/` | `examId,paperId` | ✅ 0 |
| `/zhixuebao/report/paper/getLostTopicAndAnalysis` | `examId,paperId` | ✅ 0（数学）/ 40217（语文） |
| `/zhixuebao/report/exam/getLevelTrend` | `examId,pageIndex,pageSize,startSchoolYear,endSchoolYear` | ✅ |
| `/zhixuebao/report/exam/getSubjectDiagnosis` | `examId` | ✅ 0 |
| `/zhixuebao/base/common/academicYear` | — | ✅ 0（**必须带 XToken 头**，否则 Spring 返回 400） |
| `/zhixuebao/zhixuebao/friendmanage/` | `d=<ts>` | ✅ 200，返回班级列表（家长也可访问） |
| `https://mhw.zhixue.com/homework_middle_service/stuapp/getStudentHomeWorkList` | `pageIndex,completeStatus,pageSize,subjectCode,token=<XToken>,createTime` | ✅ `{"code":200,"info":"操作成功","result":{"totalCount":0,"list":[],"nowDate":...}}`（无作业） |
| `/container/personal/getPersonalMessage/` | `_t,pageIndex,pageSize,type=personalMsg,_` | ✅ 200 空列表 |

家长账号不可用（参考库中已标注 `NotImplementedError` / 实测无意义）：
- `/container/container/student/account/` → 返回 `{"user_score":0,"user_vipLevel":0,...}`（非学生结构）
- `/container/rebuild/student/studentAccountNew` → 404

---

## 3. 学生端接口（🔍 参考库 `zhixuewang-python` v1.5.1）

> 以下来自参考库源码，未用学生账号在 2026-12-15 实测；学生账号登录后可直接用 `tools/probe.py` 的 student 分支验证。
> 统一要求：Cookie（含 `loginUserName`，并设置 `uname=base64(loginUserName)`）+ 1.4 签名头 + XToken（`XToken` 头）。

### 3.1 账号

| 方法 | 路径 | 参数 | 返回/说明 |
|---|---|---|---|
| GET | `/container/getCurrentUser` | — | `result.role == "student"` |
| GET | `/container/container/student/account/` | — | `student.{id,name,code,avatar,gender,loginName,mobile,clazz{id,name,division{grade{code,name,phase{code,name}},school{id,name}}}}` |
| GET | `/container/app/token/getToken` | — | XToken |

### 3.2 考试与成绩

| 方法 | 路径 | 参数 | 说明 |
|---|---|---|---|
| GET | `/zhixuebao/base/common/academicYear` | — | 学年 `[{name,code,beginTime,endTime}]` |
| GET | `/zhixuebao/report/exam/getRecentExam` | `startSchoolYear,endSchoolYear` | 最新考试 `examInfo.examId/examName/subjectScores[]/gradeCode/isFinal` |
| GET | `/zhixuebao/report/exam/getUserExamList` | `pageIndex,pageSize,startSchoolYear,endSchoolYear` | 分页考试列表 `result.examList[{examId,examName,examCreateDateTime}]`、`result.hasNextPage` |
| GET | `/zhixuebao/report/exam/getReportMain` | `examId` | 成绩：`result.paperList[{paperId,subjectName,subjectCode,standardScore,userScore}]`、`result.totalScore` |
| GET | `/zhixuebao/report/checksheet/` | `examId,paperId` | 原卷图片 + `sheetDatas`（见 §2.4 #16） |
| GET | `/zhixuebao/report/exam/getLevelTrend` | `examId,pageIndex,pageSize,startSchoolYear,endSchoolYear` | 排名/等级趋势 |
| GET | `/zhixuebao/report/paper/getLevelTrend` | `examId,pageIndex,pageSize,paperId,startSchoolYear,endSchoolYear` | 单科趋势 |
| GET | `/zhixuebao/report/exam/getSubjectDiagnosis` | `examId` | 学科诊断（`result.list[].subjectCode/myRank`），参考库用它反推班级排名：`class_rank = round(num - (100-myRank)/100*(num-1))` |
| GET | `/zhixuebao/report/paper/getExamPointsAndScoringAbility` | `examId,paperId` | 知识点与得分能力 |
| GET | `/zhixuebao/report/paper/getLostTopicAndAnalysis` | `examId,paperId` | 错题本 |
| GET | `/zhixuebao/zhixuebao/friendmanage/` | `d=<ts>` | 当前年级所有班级 `clazzs[]` |
| GET | `/container/contact/student/students` | `r=<uid>student,clazzId` | 同学列表 |
| GET | `/container/contact/student/teachers` | `r=<uid>student,clazzId` | 老师列表 |

### 3.3 作业（参考库，注意 issue #112 提到接口已变更/可能受限）

| 方法 | 路径 | 参数/体 |
|---|---|---|
| GET | `https://mhw.zhixue.com/homework_middle_service/stuapp/getStudentHomeWorkList` | `pageIndex=2,completeStatus=0|1,pageSize,subjectCode="-1",token=<XToken>,createTime=0` |
| POST | `https://mhw.zhixue.com/hw/manage/homework/redeploy` | JSON `{base:{appId:"WNLOIVE",appVersion:"",sysVersion:"v1001",sysType:"web",packageName:"com.iflytek.edu.hw",udid:<uid>,expand:{}},params:{hwId}}`，头 `Authorization: <XToken>` → 自由出题作业资源/答案 |
| POST | `https://mhw.zhixue.com/hwreport/question/listView` | JSON `{base:{appId:"OAXI57PG",...},params:{classId,hwId}}`，头 `Authorization: <XToken>` → 题库练习答案 |

### 3.4 账号相关（通用）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/container/personal/getPersonalMessage/` | 私信列表 |
| POST | `/container/personal/sendPersonalMsg/` | 发私信 `receiverId, content, type=personalMsg` |

---

## 4. 教师端接口（🔍 参考库 + 前端静态分析）

> 未用教师账号实测。参考库 `teacher/urls.py`、`teacher/teacher.py` 中已验证的调用：

| 方法 | 路径 | 参数/体 | 说明 |
|---|---|---|---|
| GET | `/container/getCurrentUser` | — | `role == "teacher"` |
| GET | `/container/container/teacher/teacherAccountNew` | — | 教师基本信息 `teacher.{id,mobile,name,roles[]}` |
| GET | `/container/rebuild/teacher/teacherAccountNew` | — | 新版教师账号信息（前端 `commonhead` 使用） |
| GET | `/paperfresh/api/common/getCurrentUser` | Referer `.../paperfresh/dist/assets/expertPaper.html` | 教师详细信息（学校、学段、学科、班级等） |
| GET | `/api-classreport/class/getAcademicTermTeachingCycle/` | — | 学期/教学周期 `termTeachingCycleMap`、`schoolId` |
| GET | `/api-classreport/class/classReportList/` | `examName,gradeCode,classId,subjectCode,examTypeCode,pageSize,pageIndex,searchType,circlesYear,termId,teachingCycleId,startTime,endTime` | 教师考试列表 `result.classPaperSummaryList[]`、`pageInfo.allPages` |
| GET | `/configure/class/getSubjectsIncludeSubAndGroup` | `examId` | 考试科目 `result[].{topicSetId,subjectName,subjectCode,standScore,isSubjectGroup}` |
| POST | `/api-classreport/class/examInfo/` | form `examId` | 考试详情（班级、科目、学校） |
| GET | `/exam/marking/schoolClass` | `schoolId,markingPaperId` | 参加考试的班级列表 `[{classId,className,gradeCode,gradeName,schoolId}]` |
| POST | `https://pt-ali-bj-re.zhixue.com/marking/marking/markingTopicProgress/` | form `markingPaperId`，头 `token: <XToken>` | 阅卷进度 `[{topicNumber,comleteRate,completeCount,allCount}]` |
| GET | `/classreport/class/student/checksheet/` | `userId,paperId` | 学生原卷 HTML（解析 `var totalScore/sheetDatas/sheetImages`） |
| GET | `/container/app/token/getToken` | — | 教师 token |

### 4.1 前端静态分析得到的其他教师端接口（`recon/js/freshreport/`）

前端 `htm-freshreport`（`static-freshreport/3.0.3254`，报告/学情分析）中还有大量 `/api-classreport/*`、`/api-teacher/*`、`/configure/class/*` 路径，详见 `recon/js/endpoints.txt`（由脚本提取）。常用示例：

- `/api-classreport/class/getCurrentUserInfo`、`/api-classreport/common/getCurrentUser`
- `/api-classreport/class/getSubjectDetail/`、`/api-classreport/class/getSubjectExamSummary/`
- `/api-classreport/class/getSubjectExamScoreSections/`、`/api-classreport/class/singleScoreList/`
- `/api-classreport/class/getClassUserKnowStuScore/`、`/api-classreport/class/getExamSelectStaticsInfo/`
- `/api-classreport/class/downloadStuExamPdfTask/`、`/api-classreport/class/downloadExcelTask/`
- `/api-teacher/api/studentScore/getStudentScoreList`、`/api-teacher/api/studentScore/studentExamScore`
- `/api-teacher/api/examAnalysis/*`、`/api-teacher/api/paper*`、`/api-teacher/api/downloadTask/*`
- `/api-teacher/report/index`、`/api-teacher/report/getSecondNavVue`
- `/configure/class/*`（报告设置）、`/configure/template/*`、`/configure/auth/*`

此外 `recon/js/app.86523d485a917845f76e.js`（容器 vessel）中有：
`/api-classreport/class/getViewReportUrl`、`/api-classreport/package/reportDayLimit`、`/api-teacher/auth/getReportDetailPageAuth`、`/container/container/teacher/getSchoolPackageInfo`、`/container/container/teacher/setUserRole`、`/container/newWeb/*` 等。

---

## 5. 登录流程（静态分析，来自 `recon/js/login.js`、`recon/js/rc4.js`）

当前网页登录入口为 `https://www.zhixue.com/login.html`（旧 `wap_login.html` 已非主流程）。

1. 页面加载后：
   - `GET /loginState/` → 若 `result == "success"` 直接跳转。
   - 否则读取 `casUrl`、`serviceUrl`，调用 `checkValidCas(casUrl, serviceUrl)`：
     - JSONP `GET <casUrl>/login?service=<encoded serviceUrl>&callback=...` → 若 `result==="success"` 且 `code===1001`，取 `data.st`（ST 票据）；
     - `POST <serviceUrl>`（form `action=login&ticket=<st>`）→ 返回文本 `success` 即登录成功。
   - 未登录时还会跳 `open.changyan.com/sso/ac?service=...`。
2. 账号密码登录（前端 JS）：
   ```
   POST /tlsysapp/edition/login?from=web_login
   Content-Type: application/x-www-form-urlencoded
   loginName=<账号>&password=<hex>&description=encrypt
   ```
   - `password = toHexString(rc4(明文密码, "iflytzhixueweb"))`（RC4 密钥 `iflytzhixueweb`，见 `recon/js/rc4.js`，输出小写十六进制；<16 的字节补前导 0）。
   - 响应 `result` 可能为：`success` / `fail`；失败时 `message` 可能是：
     - `needValidName`：需要姓名验证 → `POST /tlsysapp/login/validateName/`，form `loginName,password,name,description=encrypt`
     - `riskPassword` / `riskAccount`：需身份核对改密
     - `freezeAccount`：账号冻结
     - `redirectAccount`：账号引流跳转
   - 可能触发极验（Geetest）验证码或图片验证码 `panelImageCode`。
3. 扫码登录：
   - `POST /tlsysapp/edition/code/create`，form `deviceId=<SSO.getDeviceId()>` → `data.codeId`、`data.homeIndex`
   - 二维码内容 = Base64(`<origin>/edition/code/login?deviceId=...&codeId=...&from=zhixue_web_login&redirectUrl=...`)
   - 轮询 `POST /tlsysapp/edition/code/status`，form `deviceId,codeId` → `data.status`: 0 失效 / 1 未登录 / 2 已登录 / 3 锁定 / 4 引流
4. 其他登录相关接口（静态分析提取）：
   - `GET /tlsysapp/login/getServiceUrl`
   - `GET /container/commonModule/getUserCustomPackage`
   - `GET /container/commonModule/getBannerListForWeb/`
   - `POST /container/protocol/updateStatus/`、`GET /container/protocol/checkStatus/`
   - `POST /tlsysapp/modifyPwdValidateScene`
   - `GET /tlsysapp/common/getRealNameIdentifyConfig`、`/tlsysapp/common/getRealNameIdentifyInfo`
   - `GET /tlsysapp/third/to/qq|wechat|weibo`

> 参考库中的 `login_playwright()` 仍走旧地址 `https://www.zhixue.com/wap_login.html` + `#txtUserName/#txtPassword/#signup_button`；线上登录页已改为 `login.html`，且增加了 SSO/CAS 跳转与极验，旧方式可能失效。最稳妥的登录授权方式仍是浏览器登录后复制 Cookie。

---

## 6. 与参考库 `zhixuewang-python` 的差异 / 注意事项

1. **XToken 必须随鉴权头一起发送**：参考库 `get_auth_header()` 返回 `XToken`，但 `get_academic_year()` 等接口必须带上它；不带时线上返回 HTTP 400（`/zhixuebao/base/common/academicYear`）。
2. **`academicYear` 的 `beginTime`/`endTime` 已变为毫秒时间戳字符串**（如 `"1786723200000"`），不再是 `"2025"` 这样的年份。直接把它们作为 `startSchoolYear`/`endSchoolYear` 传给列表接口即可。
3. **家长账号**：参考库仅禁用 `set_base_info/get_classmates/get_clazzs`；线上家长端已迁移到新前端 `activitystudy/web-report`（`zxb-report`），新增了本文 §2 这一组 `zhixuebao/report/*` 接口（`getUserInfo`、`getPageExamList`、`getReportModules`、`getExamData`、`getAnchorReport`、`getExamPointsAndScoringAbility`、`transcript/analysis/main` 等）。
4. **XToken 的两个入口**：`/container/app/token/getToken`（参考库）与 `/addon/error/book/index`（新版家长前端）返回同一 JWT。
5. **`transcript/analysis/main`**：新版“试题解析/学情分析”页面，需要 `token=<XToken>` 与 `nonce=<8位随机数>` 两个 query 参数，返回 HTML。
6. **作业接口**：GitHub issue #112 指出旧作业接口可能返回 `{"code":"0002","info":"没有访问权限"}`；新版教师端作业相关接口见 PR #113/#114（`/api-teacher/*` 等）。
7. **时间戳单位**：`examCreateDateTime`、`beginTime`、`endTime` 为毫秒；`quiz` 数据中 `score`/`standardScore` 多为字符串或浮点混用，解析时需兼容。

---

## 7. 本次实测发现的小结（家长账号）

- `role=parent`，`getUserInfo` 返回 `curChildId`（实际学生的 userId），所有报告数据都针对该孩子。
- 最新学年 `2026-2027`；最新考试为 `高一年级第二次诊断性考试`（`examType=monthlyExam`），9 科 + 总分，`userScore=605/1050`。
- `getReportMain` 的 `paperList` 给出每科 `paperId`；用它可继续调 `checksheet`、`getLostTopicAndAnalysis`、`getAnchorReport`、`getExamPointsAndScoringAbility`、`getLevelTrend`（单科）等。
- `checksheet` 的 `sheetDatas` 内含 `answerRecordDetails`（逐题 answer/isCorrect/score/standardScore，主观题含 `subTopics[].teacherMarkingRecords`）。
- 数学 `getLostTopicAndAnalysis` 返回 10 道错题（`analysisHtml`/`contentHtml`/`standardAnswer`/`userAnswer` 等完整字段）；语文返回 `40217`。
- `getBestAnswer` 需要 `topicId + subjectCode + topicNumberList`；当前题目无学霸答案时 `result` 为空字符串。
- 一批统计类接口（`getScoreDistribution`、`getScoreGap`、`getLevelGap`、`getChangeTrend`、`getStudyStrategy`、`getConclusion`、`getScoreContrast`、`getIntelligentWriteAbility`）返回 `errorCode=1111 没有权限访问`（与学校报告设置 / 账号权限 / VIP 有关）。
