#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
智学网 API 探测工具
====================
用法:
    .venv/Scripts/python tools/probe.py --cookie-file cookie.txt [--whoami]

cookie.txt 支持两种格式（任选其一）:
  1. 纯 Cookie 头字符串:  loginUserName=xxx; ...; JSESSIONID=xxx; tlsysSessionId=xxx
  2. 浏览器 DevTools 里 "Copy as cURL" 的整段命令（会自动提取 -H 'Cookie: ...'）

功能:
  - 解析登录态，确认账号角色（student / teacher / parent）
  - 获取 XToken
  - 按角色依次探测接口，保存原始响应到 captures/<时间戳>/
  - 生成简洁的探测摘要

注意: captures/ 目录内含个人敏感信息，切勿提交到公开仓库。
"""
import argparse
import base64
import hashlib
import json
import re
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://www.zhixue.com"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
AUTH_SALT = "iflytek!@#123student"


# --------------------------------------------------------------------------
# cookie 解析
# --------------------------------------------------------------------------
def parse_cookie_file(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8-sig", errors="ignore").strip()
    cookies: dict[str, str] = {}

    # 1) 尝试从 cURL 中提取 Cookie
    m = re.search(r"-H\s+['\"]Cookie:\s*([^'\"]+)['\"]", text, re.I)
    if not m:
        m = re.search(r"^\s*cookie:\s*(.+)$", text, re.I | re.M)
    if not m:
        m = re.search(r"-b\s+['\"]([^'\"]+)['\"]", text, re.I)
    if m:
        cookie_str = m.group(1)
    else:
        cookie_str = text

    # 去掉可能的前缀 "Cookie:"
    cookie_str = re.sub(r"^Cookie:\s*", "", cookie_str.strip(), flags=re.I)

    for part in re.split(r";\s*", cookie_str):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        cookies[k.strip()] = v.strip()
    # 保留浏览器原始 Cookie 头（同名 cookie 可能出现在不同 domain/path 下，不能去重）
    raw = "; ".join(part.strip() for part in re.split(r";\s*", cookie_str) if "=" in part)
    return cookies, raw


# --------------------------------------------------------------------------
# 认证头（参考 zhixuewang-python）
# --------------------------------------------------------------------------
def build_auth_headers(xtoken: str = "") -> dict:
    guid = str(uuid.uuid4())
    ts = str(int(time.time() * 1000))
    token = hashlib.md5((guid + ts + AUTH_SALT).encode("utf-8")).hexdigest()
    headers = {
        "authbizcode": "0001",
        "authguid": guid,
        "authtimestamp": ts,
        "authtoken": token,
    }
    if xtoken:
        headers["XToken"] = xtoken
    return headers


def make_session(cookies: dict, raw_cookie: str = "") -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    s.headers.update(
        {
            "User-Agent": UA,
            "Referer": "https://www.zhixue.com/",
            "Accept": "application/json, text/plain, */*",
        }
    )
    # 直接用原始 Cookie 头，避免同名 cookie 被 cookiejar 合并覆盖
    if raw_cookie:
        s.headers["Cookie"] = raw_cookie
    else:
        for k, v in cookies.items():
            s.cookies.set(k, v, domain="www.zhixue.com", path="/")
        if cookies.get("loginUserName") and not cookies.get("uname"):
            s.cookies.set(
                "uname",
                base64.b64encode(cookies["loginUserName"].encode("utf-8")).decode("ascii"),
                domain="www.zhixue.com",
                path="/",
            )
    return s


# --------------------------------------------------------------------------
# 探测框架
# --------------------------------------------------------------------------
class Prober:
    def __init__(self, session: requests.Session, out_dir: Path):
        self.s = session
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.summary: list[dict] = []
        self.xtoken = ""

    def _save(self, name: str, resp: requests.Response):
        ctype = resp.headers.get("content-type", "")
        ext = "json" if ("json" in ctype or resp.text.strip().startswith(("{", "["))) else "txt"
        body = resp.text
        fname = f"{name}.{ext}"
        (self.out_dir / fname).write_text(body, encoding="utf-8", errors="replace")
        return fname

    def probe(
        self,
        name: str,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        data: dict | None = None,
        json_body: dict | None = None,
        auth: bool = False,
        use_xtoken_header: bool = False,
        xtoken_as_bearer: bool = False,
        extra_headers: dict | None = None,
        allow_redirects: bool = True,
        tag: str = "",
    ) -> dict:
        headers = dict(extra_headers or {})
        if auth:
            # 线上所有需要鉴权的接口都同时带 XToken（JWT）头
            headers.update(build_auth_headers(self.xtoken))
        if xtoken_as_bearer and self.xtoken:
            headers["Authorization"] = self.xtoken
        try:
            resp = self.s.request(
                method,
                url,
                params=params,
                data=data,
                json=json_body,
                headers=headers,
                allow_redirects=allow_redirects,
                timeout=30,
            )
        except Exception as e:  # noqa: BLE001
            rec = {"name": name, "tag": tag, "ok": False, "error": repr(e)}
            self.summary.append(rec)
            print(f"[ERR ] {name:<42} {rec['error']}")
            return rec

        preview = ""
        try:
            preview = resp.text[:300].replace("\n", " ")
        except Exception:  # noqa: BLE001
            pass
        fname = self._save(name, resp)
        rec = {
            "name": name,
            "tag": tag,
            "method": method,
            "url": url,
            "params": params,
            "status": resp.status_code,
            "content_type": resp.headers.get("content-type", ""),
            "location": resp.headers.get("location", ""),
            "file": fname,
            "preview": preview,
        }
        self.summary.append(rec)
        loc = f" -> {rec['location'][:80]}" if rec["location"] else ""
        print(f"[{resp.status_code:>3}] {name:<42} {resp.text[:120]!r}{loc}")
        return rec

    def get_json(self, name: str) -> dict | None:
        for rec in reversed(self.summary):
            if rec["name"] == name and rec.get("file"):
                try:
                    return json.loads((self.out_dir / rec["file"]).read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    return None
        return None

    def dump(self):
        (self.out_dir / "_summary.json").write_text(
            json.dumps(self.summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )


# --------------------------------------------------------------------------
# 各角色探测流程
# --------------------------------------------------------------------------
def fetch_xtoken(p: Prober) -> str:
    # 两个入口都能拿 XToken（JWT）：容器接口 / 老接口 addon/error/book/index
    rec = p.probe("00_getToken", "GET", f"{BASE}/container/app/token/getToken", auth=True, tag="auth")
    p.probe("00b_getToken_addon", "GET", f"{BASE}/addon/error/book/index", auth=True, tag="auth")
    if rec.get("file"):
        try:
            data = json.loads((p.out_dir / rec["file"]).read_text(encoding="utf-8"))
            if data.get("result"):
                return str(data["result"])
        except Exception:  # noqa: BLE001
            pass
    return ""


def probe_common(p: Prober):
    p.probe("01_loginState", "GET", f"{BASE}/loginState/", tag="common")
    rec = p.probe("02_getCurrentUser", "GET", f"{BASE}/container/getCurrentUser", tag="common")
    p.probe("03_userPlainInfo", "GET", f"{BASE}/container/web/login/getUserPlainInfo", auth=True, tag="common")
    p.probe("04_getUserCustomPackage", "GET", f"{BASE}/container/commonModule/getUserCustomPackage", tag="common")
    p.probe("05_checkIsNewWeb", "GET", f"{BASE}/container/newWeb/checkIsNewWeb", tag="common")
    return rec


def probe_student(p: Prober, role_data: dict):
    uid = role_data.get("id", "")
    p.probe("s01_account", "GET", f"{BASE}/container/container/student/account/", tag="student")
    p.probe("s02_account_rebuild", "GET", f"{BASE}/container/rebuild/student/studentAccountNew", tag="student")

    # 学年
    p.probe("s03_academicYear", "GET", f"{BASE}/zhixuebao/base/common/academicYear", auth=True, tag="student")

    # 学年取值（默认回退）
    years = []
    ay = p.get_json("s03_academicYear") or {}
    for y in (ay.get("result") or []) if isinstance(ay.get("result"), list) else []:
        years.append((y.get("beginTime", ""), y.get("endTime", "")))
    if not years:
        years = [("2024", "2025"), ("2025", "2026"), ("2026", "2027")]
    begin, end = years[0]

    p.probe(
        "s04_recentExam", "GET", f"{BASE}/zhixuebao/report/exam/getRecentExam",
        params={"startSchoolYear": begin, "endSchoolYear": end}, auth=True, tag="student",
    )
    p.probe(
        "s05_examList", "GET", f"{BASE}/zhixuebao/report/exam/getUserExamList",
        params={"pageIndex": 1, "pageSize": 10, "startSchoolYear": begin, "endSchoolYear": end},
        auth=True, tag="student",
    )

    # 尝试拿到 examId
    exam_id = ""
    for nm in ("s04_recentExam", "s05_examList"):
        d = p.get_json(nm) or {}
        r = d.get("result")
        if isinstance(r, dict):
            if r.get("examInfo", {}).get("examId"):
                exam_id = r["examInfo"]["examId"]
                break
            for e in r.get("examList") or []:
                if e.get("examId"):
                    exam_id = e["examId"]
                    break
        if exam_id:
            break

    if exam_id:
        p.probe(
            "s06_reportMain", "GET", f"{BASE}/zhixuebao/report/exam/getReportMain",
            params={"examId": exam_id}, auth=True, tag="student",
        )
        # 取 paperId（topicSetId）
        rm = p.get_json("s06_reportMain") or {}
        papers = ((rm.get("result") or {}).get("paperList") or []) if isinstance(rm.get("result"), dict) else []
        paper_id = papers[0].get("paperId", "") if papers else ""
        if paper_id:
            p.probe(
                "s07_checksheet", "GET", f"{BASE}/zhixuebao/report/checksheet/",
                params={"examId": exam_id, "paperId": paper_id}, auth=True, tag="student",
            )
            p.probe(
                "s08_errorbook", "GET", f"{BASE}/zhixuebao/report/paper/getLostTopicAndAnalysis",
                params={"examId": exam_id, "paperId": paper_id}, auth=True, tag="student",
            )
        p.probe(
            "s09_examLevelTrend", "GET", f"{BASE}/zhixuebao/report/exam/getLevelTrend",
            params={"examId": exam_id, "pageIndex": 1, "pageSize": 1, "startSchoolYear": begin, "endSchoolYear": end},
            auth=True, tag="student",
        )
        p.probe(
            "s10_subjectDiagnosis", "GET", f"{BASE}/zhixuebao/report/exam/getSubjectDiagnosis",
            params={"examId": exam_id}, auth=True, tag="student",
        )

    # 班级/同学
    p.probe("s11_clazzs", "GET", f"{BASE}/zhixuebao/zhixuebao/friendmanage/", params={"d": int(time.time())}, tag="student")
    clazz_id = ""
    acc = p.get_json("s01_account") or {}
    try:
        clazz_id = acc["student"]["clazz"]["id"]
    except Exception:  # noqa: BLE001
        pass
    if clazz_id and uid:
        p.probe(
            "s12_classmates", "GET", f"{BASE}/container/contact/student/students",
            params={"r": f"{uid}student", "clazzId": clazz_id}, tag="student",
        )
        p.probe(
            "s13_teachers", "GET", f"{BASE}/container/contact/student/teachers",
            params={"r": f"{uid}student", "clazzId": clazz_id}, tag="student",
        )

    # 作业
    if p.xtoken:
        p.probe(
            "s14_homeworkList", "GET",
            "https://mhw.zhixue.com/homework_middle_service/stuapp/getStudentHomeWorkList",
            params={"pageIndex": 2, "completeStatus": 0, "pageSize": 20, "subjectCode": "-1",
                    "token": p.xtoken, "createTime": 0},
            tag="student",
        )
    # 私信
    ts = int(time.time() * 1000)
    p.probe(
        "s15_personalMessages", "GET", f"{BASE}/container/personal/getPersonalMessage/",
        params={"_t": ts, "pageIndex": 1, "pageSize": 20, "type": "personalMsg", "_": ts - 300},
        tag="student",
    )


def probe_parent(p: Prober, role_data: dict):
    """家长账号：新版学情报告（activitystudy / zxb-report）链路"""
    p.probe("p01_getUserInfo", "GET", f"{BASE}/zhixuebao/base/common/getUserInfo", auth=True, tag="parent")
    p.probe("p02_academicYear", "GET", f"{BASE}/zhixuebao/base/common/academicYear", auth=True, tag="parent")
    p.probe("p03_recentExamInfo", "GET", f"{BASE}/zhixuebao/report/getRecentExamInfo", auth=True, tag="parent")
    p.probe("p04_reportBaseInfo", "GET", f"{BASE}/zhixuebao/report/exam/reportList/baseInfo", auth=True, tag="parent")

    # 学年
    years = []
    ay = p.get_json("p02_academicYear") or {}
    if isinstance(ay.get("result"), list):
        for y in ay["result"]:
            years.append((y.get("beginTime", ""), y.get("endTime", "")))
    if not years:
        years = [("2025", "2026"), ("2026", "2027")]
    begin, end = years[0]

    p.probe(
        "p05_pageExamList", "GET", f"{BASE}/zhixuebao/report/getPageExamList",
        params={"pageIndex": 1, "pageSize": 10, "reportType": "exam",
                "startSchoolYear": begin, "endSchoolYear": end, "actualPosition": 0},
        auth=True, tag="parent",
    )
    p.probe(
        "p06_reportExamList", "GET", f"{BASE}/zhixuebao/report/exam/getUserExamList",
        params={"pageIndex": 1, "pageSize": 10, "reportType": "exam",
                "startSchoolYear": begin, "endSchoolYear": end, "actualPosition": 0},
        auth=True, tag="parent",
    )
    p.probe(
        "p07_recentExam", "GET", f"{BASE}/zhixuebao/report/exam/getRecentExam",
        params={"startSchoolYear": begin, "endSchoolYear": end},
        auth=True, tag="parent",
    )

    # 提取 examId / 科目
    exam_id, paper_id, subject_code = "", "", ""
    for nm in ("p05_pageExamList", "p06_reportExamList", "p03_recentExamInfo", "p07_recentExam"):
        d = p.get_json(nm) or {}
        r = d.get("result")
        if isinstance(r, dict):
            for key in ("examInfoList", "examList"):
                lst = r.get(key)
                if lst:
                    exam_id = lst[0].get("examId", "")
                    break
            if not exam_id and isinstance(r.get("examInfo"), dict):
                exam_id = r["examInfo"].get("examId", "")
            if not exam_id and r.get("examId"):
                exam_id = r["examId"]
        if exam_id:
            break

    if exam_id:
        p.probe("p08_reportMain", "GET", f"{BASE}/zhixuebao/report/exam/getReportMain",
                params={"examId": exam_id}, auth=True, tag="parent")
        p.probe("p09_modules", "GET", f"{BASE}/zhixuebao/report/common/getModules",
                params={"examId": exam_id, "tag": "ZXB_REPORT_EXAM", "reportTag": "ZXB_NEW_REPORT"},
                auth=True, tag="parent")
        p.probe("p10_menuConfig", "GET", f"{BASE}/zhixuebao/report/common/config",
                params={"examId": exam_id, "subjectCode": "", "tag": "report_addition", "group": "POCKET"},
                auth=True, tag="parent")

        rm = p.get_json("p08_reportMain") or {}
        r = rm.get("result") if isinstance(rm.get("result"), dict) else {}
        papers = r.get("paperList") or []
        if papers:
            paper_id = papers[0].get("paperId", "")
            subject_code = papers[0].get("subjectCode", "")

        if paper_id:
            p.probe("p11_checksheet", "GET", f"{BASE}/zhixuebao/report/checksheet/",
                    params={"examId": exam_id, "paperId": paper_id}, auth=True, tag="parent")
            p.probe("p12_errorbook", "GET", f"{BASE}/zhixuebao/report/paper/getLostTopicAndAnalysis",
                    params={"examId": exam_id, "paperId": paper_id}, auth=True, tag="parent")
            p.probe("p13_levelTrend", "GET", f"{BASE}/zhixuebao/report/exam/getLevelTrend",
                    params={"examId": exam_id, "pageIndex": 1, "pageSize": 1,
                            "startSchoolYear": begin, "endSchoolYear": end},
                    auth=True, tag="parent")
            p.probe("p14_subjectDiagnosis", "GET", f"{BASE}/zhixuebao/report/exam/getSubjectDiagnosis",
                    params={"examId": exam_id}, auth=True, tag="parent")

            # 学情分析 HTML 页面（token= XToken, nonce=8位随机数）
            nonce = "".join(str(int(time.time() * 1000) % 10) for _ in range(8))
            p.probe(
                "p15_transcript_analysis",
                "GET",
                f"{BASE}/zhixuebao/zhixuebao/transcript/analysis/main/",
                params={
                    "subjectCode": subject_code or "00",
                    "classId": "undefined",
                    "paperId": paper_id,
                    "examId": exam_id,
                    "token": p.xtoken,
                    "startSchoolYear": begin,
                    "endSchoolYear": end,
                    "nonce": nonce,
                },
                extra_headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
                tag="parent",
            )

        # ---- 路由配置（新版报告前端会据此切换报告 API 的 host） ----
        p.probe(
            "p16_routingConfig", "GET",
            f"{BASE}/routingconfig/reportRoutingConfig/getReportCloudRoutingHostByUserId",
            params={"token": p.xtoken, "userId": role_data.get("id", ""), "t": int(time.time() * 1000)},
            auth=True, tag="parent",
        )

        # ---- 单科报告（paper-level）扩展接口 ----
        ep = None
        if papers:
            ep = next((x for x in papers if x.get("subjectCode") == "02"), None) or papers[0]
        if ep and ep.get("paperId"):
            pid = ep["paperId"]
            base_params = {"examId": exam_id, "paperId": pid}
            for nm, path, extra in [
                ("p21_paperChangeTrend", "/zhixuebao/report/paper/getChangeTrend",
                 {"pageIndex": 1, "pageSize": 5}),
                ("p22_paperLevelTrend", "/zhixuebao/report/paper/getLevelTrend",
                 {"pageIndex": 1, "pageSize": 1, "startSchoolYear": begin, "endSchoolYear": end}),
                ("p23_paperScoreDistribution", "/zhixuebao/report/paper/getScoreDistribution", {}),
                ("p24_paperScoreGap", "/zhixuebao/report/paper/getScoreGap", {}),
                ("p25_paperLevelGap", "/zhixuebao/report/paper/getLevelGap", {}),
                ("p26_paperLostTopicAnalysis", "/zhixuebao/report/paper/getLostTopicAndAnalysis", {}),
                ("p27_paperBestAnswer", "/zhixuebao/report/paper/getBestAnswer", {}),
                ("p28_paperAnchorReport", "/zhixuebao/report/paper/getAnchorReport", {}),
                ("p29_paperExamPoints", "/zhixuebao/report/paper/getExamPointsAndScoringAbility", {}),
                ("p30_paperIntelligentWrite", "/zhixuebao/report/paper/getIntelligentWriteAbility", {}),
            ]:
                p.probe(nm, "GET", f"{BASE}{path}", params={**base_params, **extra},
                        auth=True, tag="parent")

        # ---- 全科报告（exam-level）扩展接口 ----
        exam_params = {"examId": exam_id}
        for nm, path, extra in [
            ("p31_examChangeTrend", "/zhixuebao/report/exam/getChangeTrend",
             {"pageIndex": 1, "pageSize": 5}),
            ("p32_examScoreDistribution", "/zhixuebao/report/exam/getScoreDistribution", {}),
            ("p33_examScoreGap", "/zhixuebao/report/exam/getScoreGap", {}),
            ("p34_examLevelGap", "/zhixuebao/report/exam/getLevelGap", {}),
            ("p35_examStudyStrategy", "/zhixuebao/report/exam/getStudyStrategy", {}),
            ("p36_examConclusion", "/zhixuebao/report/exam/getConclusion", {}),
            ("p37_examThreePlusXData", "/zhixuebao/report/exam/getThreePlusXData", {}),
            ("p38_examThreePlusXLevel", "/zhixuebao/report/exam/getThreePlusXLevelData", {}),
            ("p39_examScoreContrast", "/zhixuebao/report/exam/getScoreContrast", {}),
            ("p40_examData", "/zhixuebao/report/exam/getExamData", {}),
        ]:
            p.probe(nm, "GET", f"{BASE}{path}", params={**exam_params, **extra},
                    auth=True, tag="parent")

        # ---- 兼容参考库的学生端接口（家长账号同样可用的一部分） ----
        p.probe(
            "p41_legacyRecentExam", "GET", f"{BASE}/zhixuebao/report/exam/getRecentExam",
            params={"startSchoolYear": begin, "endSchoolYear": end}, auth=True, tag="parent",
        )
        p.probe(
            "p42_legacyExamList", "GET", f"{BASE}/zhixuebao/report/exam/getUserExamList",
            params={"pageIndex": 1, "pageSize": 10, "startSchoolYear": begin, "endSchoolYear": end},
            auth=True, tag="parent",
        )


def probe_teacher(p: Prober, role_data: dict):
    p.probe("t01_teacherAccountNew", "GET", f"{BASE}/container/container/teacher/teacherAccountNew", tag="teacher")
    p.probe("t02_teacherAccountRebuild", "GET", f"{BASE}/container/rebuild/teacher/teacherAccountNew", tag="teacher")
    r = p.probe(
        "t03_advancedInfo", "GET", f"{BASE}/paperfresh/api/common/getCurrentUser",
        extra_headers={"referer": "https://www.zhixue.com/paperfresh/dist/assets/expertPaper.html"},
        tag="teacher",
    )
    if r.get("status") == 302:
        p.probe(
            "t03b_advancedInfo_noredirect", "GET", f"{BASE}/paperfresh/api/common/getCurrentUser",
            allow_redirects=False, tag="teacher",
        )

    p.probe("t04_teachingCycle", "GET", f"{BASE}/api-classreport/class/getAcademicTermTeachingCycle/", tag="teacher")
    p.probe("t05_classReportList", "GET", f"{BASE}/api-classreport/class/classReportList/",
            params={"pageSize": 10, "pageIndex": 1}, tag="teacher")
    p.probe("t06_apiTeacherCurrentUser", "GET", f"{BASE}/api-classreport/class/getCurrentUserInfo", tag="teacher")
    p.probe("t07_configureCurrentUser", "GET", f"{BASE}/configure/class/getCurrentUserInfo", tag="teacher")
    p.probe("t08_schoolPackage", "GET", f"{BASE}/container/container/teacher/getSchoolPackageInfo", tag="teacher")

    # 从 classReportList 取 examId
    exam_id = ""
    d = p.get_json("t05_classReportList") or {}
    try:
        exam_id = d["result"]["classPaperSummaryList"][0]["data"]["examId"]
    except Exception:  # noqa: BLE001
        pass
    if exam_id:
        p.probe("t09_examSubjects", "GET", f"{BASE}/configure/class/getSubjectsIncludeSubAndGroup",
                params={"examId": exam_id}, tag="teacher")
        p.probe("t10_examInfo", "POST", f"{BASE}/api-classreport/class/examInfo/",
                data={"examId": exam_id}, tag="teacher")
        p.probe("t11_viewReportUrl", "GET", f"{BASE}/api-classreport/class/getViewReportUrl",
                params={"examId": exam_id}, tag="teacher")
        subjects = p.get_json("t09_examSubjects") or {}
        topic_set_id = ""
        try:
            topic_set_id = subjects["result"][0]["topicSetId"]
        except Exception:  # noqa: BLE001
            pass
        if topic_set_id:
            p.probe("t12_markingProgress", "POST",
                    "https://pt-ali-bj-re.zhixue.com/marking/marking/markingTopicProgress/",
                    data={"markingPaperId": topic_set_id}, tag="teacher")
            p.probe("t13_schoolClasses", "GET", f"{BASE}/exam/marking/schoolClass",
                    params={"schoolId": role_data.get("school", {}).get("id", "") if isinstance(role_data.get("school"), dict) else "",
                            "markingPaperId": topic_set_id}, tag="teacher")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cookie-file", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--whoami", action="store_true", help="只确认识别登录态")
    args = ap.parse_args()

    cookie_path = Path(args.cookie_file)
    if not cookie_path.exists():
        print(f"cookie 文件不存在: {cookie_path}")
        return 2
    cookies, raw_cookie = parse_cookie_file(cookie_path)
    if not cookies:
        print("未能从文件中解析出任何 cookie")
        return 2
    print(f"已解析 {len(cookies)} 个 cookie: {', '.join(sorted(cookies))}")

    session = make_session(cookies, raw_cookie)
    out_dir = Path(args.out) if args.out else ROOT / "captures" / datetime.now().strftime("%Y%m%d_%H%M%S")
    p = Prober(session, out_dir)

    rec = p.probe("01_loginState", "GET", f"{BASE}/loginState/", tag="common")
    cur = p.probe("02_getCurrentUser", "GET", f"{BASE}/container/getCurrentUser", tag="common")
    cur_json = p.get_json("02_getCurrentUser") or {}
    result = cur_json.get("result") if isinstance(cur_json, dict) else None
    if not result:
        print("未能获取登录用户信息（cookie 可能已失效或缺少关键 cookie）")
        p.dump()
        return 1

    role = str(result.get("role", "")).lower()
    print(f"登录用户: name={result.get('name')} role={role} id={result.get('id')}")
    if args.whoami:
        p.dump()
        return 0

    p.xtoken = fetch_xtoken(p)
    print(f"XToken: {'OK' if p.xtoken else 'FAILED'}")
    probe_common(p)
    if role == "student":
        probe_student(p, result)
    elif role == "parent":
        probe_parent(p, result)
    elif role == "teacher":
        probe_teacher(p, result)
    else:
        print(f"角色 {role!r} 暂未定义专门探测流程，只执行公共探测")
        probe_student(p, result)

    p.dump()
    print(f"\n完成，原始响应保存在: {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
