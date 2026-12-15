#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
智学网 API 客户端（逆向整理版）
================================
基于对 www.zhixue.com 线上接口的实测（家长账号）+ 参考库 zhixuewang-python 整理。

用法示例:
    from zxw import ZxwClient
    c = ZxwClient.from_cookie_file("cookie.txt")
    print(c.current_user())
    exams = c.exam_list()            # 最新学年考试列表
    report = c.report_main(exams[0]["examId"])
    print(report["totalScore"])

命令行:
    python tools/zxw.py whoami
    python tools/zxw.py years
    python tools/zxw.py exams
    python tools/zxw.py report latest
    python tools/zxw.py report latest --json
    python tools/zxw.py transcript latest <paperId> <subjectCode>
    python tools/zxw.py raw /zhixuebao/report/exam/getReportMain --param examId=xxx
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import random
import re
import sys
import time
import uuid
from pathlib import Path

import requests

BASE = "https://www.zhixue.com"
AUTH_SALT = "iflytek!@#123student"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class ZxwError(Exception):
    def __init__(self, message, payload=None):
        super().__init__(message)
        self.payload = payload


class ZxwClient:
    """智学网客户端。

    只需要登录后的 Cookie；XToken、鉴权头、路由 host 均自动处理。
    """

    def __init__(self, cookie: str, timeout: int = 30):
        cookie = cookie.strip()
        cookie = re.sub(r"^Cookie:\s*", "", cookie, flags=re.I)
        self.cookie = cookie
        self.timeout = timeout
        self.session = requests.Session()
        self.session.trust_env = False
        self.session.headers.update(
            {
                "User-Agent": UA,
                "Referer": "https://www.zhixue.com/",
                "Accept": "application/json, text/plain, */*",
                "Cookie": cookie,
            }
        )
        self._user: dict | None = None
        self._xtoken: str = ""
        self._xtoken_exp: int = 0
        self._route_host: str | None = None
        self._clock_skew_ms: int = 0

    # ------------------------------------------------------------------ #
    # 构造
    # ------------------------------------------------------------------ #
    @classmethod
    def from_cookie_file(cls, path: str | Path = "cookie.txt") -> "ZxwClient":
        """从文件读取 Cookie。文件可以是纯 Cookie 串、HTTP 请求文本或 cURL 命令。"""
        text = Path(path).read_text(encoding="utf-8-sig", errors="ignore")
        m = re.search(r"-H\s+['\"]Cookie:\s*([^'\"]+)['\"]", text, re.I)
        if not m:
            m = re.search(r"^cookie:\s*(.+)$", text, re.I | re.M)
        if not m:
            m = re.search(r"-b\s+['\"]([^'\"]+)['\"]", text, re.I)
        cookie_str = m.group(1) if m else text
        return cls(cookie_str)

    # ------------------------------------------------------------------ #
    # 底层请求
    # ------------------------------------------------------------------ #
    def _auth_headers(self) -> dict:
        guid = str(uuid.uuid4())
        ts = str(int(time.time() * 1000) - self._clock_skew_ms)
        token = hashlib.md5((guid + ts + AUTH_SALT).encode("utf-8")).hexdigest()
        return {
            "authbizcode": "0001",
            "authguid": guid,
            "authtimestamp": ts,
            "authtoken": token,
            "XToken": self.xtoken,
        }

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        data: dict | None = None,
        auth: bool = True,
        headers: dict | None = None,
        allow_redirects: bool = True,
    ) -> requests.Response:
        h = self._auth_headers() if auth else {}
        if headers:
            h.update(headers)
        return self.session.request(
            method, url, params=params, data=data, headers=h,
            timeout=self.timeout, allow_redirects=allow_redirects,
        )

    def _handle_clock_skew(self, payload: dict) -> bool:
        """errorCode 9801 表示本地时间与服务器偏差，返回是否可重试。"""
        if isinstance(payload, dict) and payload.get("errorCode") == 9801:
            r = payload.get("result")
            if isinstance(r, list) and r and r[0].get("systime"):
                self._clock_skew_ms = int(time.time() * 1000) - int(r[0]["systime"])
                return True
        return False

    def get_json(
        self,
        path: str,
        params: dict | None = None,
        *,
        base: str = BASE,
        auth: bool = True,
        method: str = "GET",
        data: dict | None = None,
        headers: dict | None = None,
    ) -> dict:
        url = path if path.startswith("http") else base.rstrip("/") + path
        for attempt in range(2):
            resp = self._request(method, url, params=params, data=data, auth=auth, headers=headers)
            try:
                payload = resp.json()
            except ValueError:
                raise ZxwError(f"响应不是 JSON (HTTP {resp.status_code}): {resp.text[:200]}")
            if attempt == 0 and self._handle_clock_skew(payload):
                continue
            return payload
        return payload

    def get_text(self, path: str, params: dict | None = None, *, base: str = BASE,
                 headers: dict | None = None) -> str:
        url = path if path.startswith("http") else base.rstrip("/") + path
        resp = self._request("GET", url, params=params, auth=True, headers=headers)
        return resp.text

    # ------------------------------------------------------------------ #
    # 登录态 / 账号
    # ------------------------------------------------------------------ #
    def login_state(self) -> dict:
        return self.get_json("/loginState/", auth=False)

    @property
    def current_user(self) -> dict:
        if self._user is None:
            payload = self.get_json("/container/getCurrentUser", auth=False)
            if payload.get("errorCode") != 200 or not payload.get("result"):
                raise ZxwError("未登录或 Cookie 已失效，请重新从浏览器复制 Cookie", payload)
            self._user = payload["result"]
        return self._user

    @property
    def role(self) -> str:
        return self.current_user.get("role", "")

    @property
    def xtoken(self) -> str:
        if self._xtoken and self._xtoken_exp > time.time() + 300:
            return self._xtoken
        payload = self.get_json("/container/app/token/getToken", auth=False,
                                headers=self._raw_auth_only())
        token = payload.get("result") or ""
        if not token:
            raise ZxwError("获取 XToken 失败", payload)
        self._xtoken = token
        self._xtoken_exp = self._jwt_exp(token) or int(time.time()) + 3600
        return token

    # 获取 XToken 本身时只需要签名头，不需要旧的 XToken
    def _raw_auth_only(self) -> dict:
        guid = str(uuid.uuid4())
        ts = str(int(time.time() * 1000) - self._clock_skew_ms)
        token = hashlib.md5((guid + ts + AUTH_SALT).encode("utf-8")).hexdigest()
        return {
            "authbizcode": "0001",
            "authguid": guid,
            "authtimestamp": ts,
            "authtoken": token,
        }

    @staticmethod
    def _jwt_exp(token: str) -> int:
        try:
            payload = token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            return int(json.loads(base64.urlsafe_b64decode(payload)).get("exp", 0))
        except Exception:  # noqa: BLE001
            return 0

    def routing_host(self) -> str:
        """新版报告前端使用的报告路由 host（失败时回退 www.zhixue.com）。"""
        if self._route_host:
            return self._route_host
        try:
            payload = self.get_json(
                "/routingconfig/reportRoutingConfig/getReportCloudRoutingHostByUserId",
                params={"token": self.xtoken, "userId": self.current_user.get("id", ""),
                        "t": int(time.time() * 1000)},
                auth=True,
            )
            host = ((payload or {}).get("data") or {}).get("host") or ""
        except Exception:  # noqa: BLE001
            host = ""
        self._route_host = host or BASE
        return self._route_host

    # ------------------------------------------------------------------ #
    # 报告基础数据
    # ------------------------------------------------------------------ #
    def user_info(self) -> dict:
        """家长/学生账号信息：userId、curChildId、vipLevel 等。"""
        return self.get_json("/zhixuebao/base/common/getUserInfo")["result"]

    def academic_years(self) -> list[dict]:
        """学年列表 [{name, code, beginTime(ms), endTime(ms)}]，按最新在前。"""
        return self.get_json("/zhixuebao/base/common/academicYear")["result"]

    def recent_exam(self, start: str, end: str) -> dict:
        """最新一次考试信息（含 subjectScores 与各科 topicSetId）。"""
        return self.get_json(
            "/zhixuebao/report/getRecentExamInfo",
            params={"startSchoolYear": start, "endSchoolYear": end},
        )

    def exam_list(
        self,
        start: str | None = None,
        end: str | None = None,
        *,
        page_index: int = 1,
        page_size: int = 10,
        report_type: str = "exam",
        actual_position: int = 0,
        keyword: str = "",
    ) -> dict:
        """考试列表。start/end 为 academic_years() 中的 beginTime/endTime（毫秒字符串）。

        返回 {examList, pagination, hasNextPage}。start/end 为空时自动取最新学年。
        """
        if start is None or end is None:
            year = self.academic_years()[0]
            start, end = year["beginTime"], year["endTime"]
        params = {
            "reportType": report_type,
            "pageIndex": page_index,
            "pageSize": page_size,
            "startSchoolYear": start,
            "endSchoolYear": end,
            "actualPosition": actual_position,
            "searchName": keyword,
        }
        return self.get_json("/zhixuebao/report/exam/getUserExamList", params=params)["result"]

    def all_exams(self, max_pages: int = 20) -> list[dict]:
        """遍历当前学年全部考试。"""
        year = self.academic_years()[0]
        start, end = year["beginTime"], year["endTime"]
        out, page, pos = [], 1, 0
        while page <= max_pages:
            r = self.exam_list(start, end, page_index=page, page_size=20, actual_position=pos)
            out.extend(r.get("examList", []))
            if not r.get("hasNextPage"):
                break
            pos = r.get("pagination", {}).get("actualPosition", len(out))
            page += 1
        return out

    def report_main(self, exam_id: str) -> dict:
        """成绩单：paperList（各科分数/满分/paperId）、totalScore。"""
        return self.get_json("/zhixuebao/report/exam/getReportMain",
                             params={"examId": exam_id})["result"]

    def exam_data(self, exam_id: str) -> dict:
        """考试下各科目的 topicSetId 与发布时间。"""
        return self.get_json("/zhixuebao/report/exam/getExamData",
                             params={"examId": exam_id})["result"]

    def modules(self, exam_id: str, paper_id: str | None = None) -> list[dict]:
        """报告可用模块配置（全科/单科）。"""
        params = {"examId": exam_id, "reportTag": "ZXB_NEW_REPORT",
                  "tag": "ZXB_REPORT_PAPER" if paper_id else "ZXB_REPORT_EXAM"}
        if paper_id:
            params["paperId"] = paper_id
        return self.get_json("/zhixuebao/report/common/getModules", params=params)["result"]

    def menu_config(self, exam_id: str, subject_code: str = "") -> list[dict]:
        params = {"examId": exam_id, "subjectCode": subject_code,
                  "tag": "report_addition", "group": "POCKET"}
        return self.get_json("/zhixuebao/report/common/config", params=params)["result"]

    # ------------------------------------------------------------------ #
    # 单科数据
    # ------------------------------------------------------------------ #
    def checksheet(self, exam_id: str, paper_id: str) -> dict:
        """答题卡/得分详情。sheetDatas / sheetImages / cutBlockDetail 均为 JSON 字符串。"""
        return self.get_json("/zhixuebao/report/checksheet/",
                             params={"examId": exam_id, "paperId": paper_id})["result"]

    def lost_topic_analysis(self, exam_id: str, paper_id: str) -> dict:
        """错题解析（丢分试题解析）：analysisHtml / contentHtml 等。"""
        return self.get_json("/zhixuebao/report/paper/getLostTopicAndAnalysis",
                             params={"examId": exam_id, "paperId": paper_id})["result"]

    def anchor_report(self, exam_id: str, paper_id: str, subject_code: str) -> dict:
        """错题知识点汇总（可练习的知识点）。"""
        return self.get_json("/zhixuebao/report/paper/getAnchorReport",
                             params={"examId": exam_id, "paperId": paper_id,
                                     "subjectCode": subject_code})["result"]

    def exam_points(self, paper_id: str) -> dict:
        """知识点及掌握程度。"""
        return self.get_json("/zhixuebao/report/paper/getExamPointsAndScoringAbility",
                             params={"paperId": paper_id})["result"]

    def best_answer(self, exam_id: str, paper_id: str, subject_code: str,
                    topic_id: str, topic_numbers: list[int]) -> dict:
        """学霸答案（题目最佳作答图片）。"""
        return self.get_json(
            "/zhixuebao/report/paper/getBestAnswer",
            params={"examId": exam_id, "paperId": paper_id, "subjectCode": subject_code,
                    "topicId": topic_id, "topicNumberList": json.dumps(topic_numbers)},
        )

    def paper_level_trend(self, exam_id: str, paper_id: str, start: str, end: str) -> dict:
        return self.get_json(
            "/zhixuebao/report/paper/getLevelTrend",
            params={"examId": exam_id, "paperId": paper_id, "pageIndex": 1, "pageSize": 1,
                    "startSchoolYear": start, "endSchoolYear": end},
        )

    def level_trend(self, exam_id: str, start: str, end: str,
                    page_index: int = 1, page_size: int = 5) -> dict:
        """近 N 次成绩变化（等级/分数趋势）。"""
        return self.get_json(
            "/zhixuebao/report/exam/getLevelTrend",
            params={"examId": exam_id, "pageIndex": page_index, "pageSize": page_size,
                    "startSchoolYear": start, "endSchoolYear": end},
        )

    def subject_diagnosis(self, exam_id: str) -> dict:
        """发挥水平学科诊断（各科百分位、偏科/很赞标签）。"""
        return self.get_json("/zhixuebao/report/exam/getSubjectDiagnosis",
                             params={"examId": exam_id})["result"]

    # ------------------------------------------------------------------ #
    # 学情分析 HTML 页 / 原卷
    # ------------------------------------------------------------------ #
    def transcript_url(self, exam_id: str, paper_id: str, subject_code: str,
                       start: str | None = None, end: str | None = None,
                       class_id: str = "undefined") -> str:
        """生成“学情分析(试题解析)”页面 URL（带 token 与 8 位随机 nonce）。"""
        if start is None or end is None:
            year = self.academic_years()[0]
            start, end = year["beginTime"], year["endTime"]
        nonce = "".join(str(random.randint(0, 9)) for _ in range(8))
        query = {
            "subjectCode": subject_code,
            "classId": class_id,
            "paperId": paper_id,
            "examId": exam_id,
            "token": self.xtoken,
            "startSchoolYear": start,
            "endSchoolYear": end,
            "nonce": nonce,
        }
        qs = "&".join(f"{k}={v}" for k, v in query.items())
        return f"{BASE}/zhixuebao/zhixuebao/transcript/analysis/main/?{qs}"

    def transcript_html(self, exam_id: str, paper_id: str, subject_code: str,
                        start: str | None = None, end: str | None = None) -> str:
        """直接以 JSON 客户端拉取学情分析 HTML 页面源码。"""
        if start is None or end is None:
            year = self.academic_years()[0]
            start, end = year["beginTime"], year["endTime"]
        nonce = "".join(str(random.randint(0, 9)) for _ in range(8))
        return self.get_text(
            "/zhixuebao/zhixuebao/transcript/analysis/main/",
            params={"subjectCode": subject_code, "classId": "undefined", "paperId": paper_id,
                    "examId": exam_id, "startSchoolYear": start, "endSchoolYear": end,
                    "nonce": nonce},
            headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
        )

    # ------------------------------------------------------------------ #
    # 兼容旧版（参考库 zhixuewang-python 中的接口；家长账号可用一部分）
    # ------------------------------------------------------------------ #
    def legacy_exam_list(self, start: str, end: str, page_index: int = 1,
                         page_size: int = 10) -> dict:
        return self.get_json(
            "/zhixuebao/report/exam/getUserExamList",
            params={"pageIndex": page_index, "pageSize": page_size,
                    "startSchoolYear": start, "endSchoolYear": end},
        )["result"]

    def legacy_recent_exam(self, start: str, end: str) -> dict:
        return self.get_json(
            "/zhixuebao/report/exam/getRecentExam",
            params={"startSchoolYear": start, "endSchoolYear": end},
        )["result"]


# ---------------------------------------------------------------------- #
# 命令行
# ---------------------------------------------------------------------- #
def _find_exam(c: ZxwClient, key: str) -> dict:
    exams = c.all_exams()
    if key in ("latest", ""):
        if not exams:
            raise ZxwError("没有考试")
        return exams[0]
    for e in exams:
        if e["examId"] == key or e["examName"] == key:
            return e
    raise ZxwError(f"未找到考试: {key}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="智学网 API 客户端")
    ap.add_argument("--cookie-file", default=str(Path(__file__).resolve().parent.parent / "cookie.txt"))
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("whoami")
    sub.add_parser("years")
    p_exams = sub.add_parser("exams")
    p_exams.add_argument("--all", action="store_true", help="遍历当前学年所有考试")
    p_exams.add_argument("--year-index", type=int, default=0)

    p_report = sub.add_parser("report")
    p_report.add_argument("exam", nargs="?", default="latest", help="examId / 考试名称 / latest")
    p_report.add_argument("--json", action="store_true")

    p_sub = sub.add_parser("subject")
    p_sub.add_argument("exam")
    p_sub.add_argument("paper_id")
    p_sub.add_argument("--json", action="store_true")

    p_tr = sub.add_parser("transcript")
    p_tr.add_argument("exam")
    p_tr.add_argument("paper_id")
    p_tr.add_argument("subject_code")
    p_tr.add_argument("--out", default="")

    p_raw = sub.add_parser("raw")
    p_raw.add_argument("path")
    p_raw.add_argument("--param", action="append", default=[], metavar="K=V")
    p_raw.add_argument("--no-auth", action="store_true")

    args = ap.parse_args(argv)
    c = ZxwClient.from_cookie_file(args.cookie_file)

    if args.cmd == "whoami":
        print(json.dumps(c.current_user, ensure_ascii=False, indent=2))
        print("role:", c.role, "| xtoken ok:", bool(c.xtoken))
    elif args.cmd == "years":
        print(json.dumps(c.academic_years(), ensure_ascii=False, indent=2))
    elif args.cmd == "exams":
        if args.all:
            items = c.all_exams()
        else:
            year = c.academic_years()[args.year_index]
            items = c.exam_list(year["beginTime"], year["endTime"])["examList"]
        for i, e in enumerate(items):
            ts = time.strftime("%Y-%m-%d", time.localtime(e["examCreateDateTime"] / 1000)) \
                if e.get("examCreateDateTime") else ""
            print(f"{i:>2} {e['examId']}  {ts}  {e['examName']}")
    elif args.cmd == "report":
        exam = _find_exam(c, args.exam)
        r = c.report_main(exam["examId"])
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            print(f"{exam['examName']}  ({exam['examId']})")
            for p in r.get("paperList", []):
                print(f"  {p['subjectName']:<6} {p['userScore']:>6} / {p['standardScore']:<6}  paperId={p['paperId']}  code={p['subjectCode']}")
            t = r.get("totalScore") or {}
            if t:
                print(f"  {'总分':<6} {t.get('userScore', 0):>6} / {t.get('standardScore', 0):<6}")
    elif args.cmd == "subject":
        exam = _find_exam(c, args.exam)
        r = c.checksheet(exam["examId"], args.paper_id)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            print(f"{exam['examName']} score={r.get('score')}/{r.get('standardScore')}")
            sd = json.loads(r.get("sheetDatas") or "{}")
            details = (sd.get("userAnswerRecordDTO") or {}).get("answerRecordDetails") or []
            for d in details:
                mark = "✓" if d.get("isCorrect") else "✗"
                print(f"  {d.get('dispTitle'):<6} {mark} {d.get('score')}/{d.get('standardScore')}  answer={str(d.get('answer'))[:40]!r}")
    elif args.cmd == "transcript":
        exam = _find_exam(c, args.exam)
        if args.out:
            html = c.transcript_html(exam["examId"], args.paper_id, args.subject_code)
            Path(args.out).write_text(html, encoding="utf-8")
            print("saved:", args.out, len(html), "chars")
        else:
            print(c.transcript_url(exam["examId"], args.paper_id, args.subject_code))
    elif args.cmd == "raw":
        params = dict(kv.split("=", 1) for kv in args.param)
        print(json.dumps(c.get_json(args.path, params=params or None, auth=not args.no_auth),
                         ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
