#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""示例：导出最新一次考试的成绩单、各科错题解析，并输出试题解析页面链接。

运行:
    .venv/Scripts/python examples/parent_dump.py [--exam latest] [--out out/]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from zxw import ZxwClient  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cookie-file", default=str(ROOT / "cookie.txt"))
    ap.add_argument("--exam", default="latest", help="examId / 考试名称 / latest")
    ap.add_argument("--out", default=str(ROOT / "out"))
    args = ap.parse_args()

    c = ZxwClient.from_cookie_file(args.cookie_file)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    exams = c.all_exams()
    if args.exam == "latest":
        exam = exams[0]
    else:
        exam = next(e for e in exams if e["examId"] == args.exam or e["examName"] == args.exam)
    exam_id = exam["examId"]
    print(f"考试: {exam['examName']} ({exam_id})")

    year = c.academic_years()[0]
    start, end = year["beginTime"], year["endTime"]

    report = c.report_main(exam_id)
    (out / "report_main.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    for p in report.get("paperList", []):
        print(f"  {p['subjectName']:<6} {p['userScore']:>6} / {p['standardScore']}")

    for p in report.get("paperList", []):
        paper_id, code, name = p["paperId"], p["subjectCode"], p["subjectName"]
        sheet = c.checksheet(exam_id, paper_id)
        (out / f"checksheet_{code}_{name}.json").write_text(
            json.dumps(sheet, ensure_ascii=False, indent=2), encoding="utf-8")

        try:
            lost = c.lost_topic_analysis(exam_id, paper_id)
            if lost:
                (out / f"lost_{code}_{name}.json").write_text(
                    json.dumps(lost, ensure_ascii=False, indent=2), encoding="utf-8")
                n = len((lost.get("wrongTopicAnalysis") or {}).get("topicList") or [])
                print(f"  [{name}] 错题解析 {n} 题")
        except Exception as e:  # noqa: BLE001
            print(f"  [{name}] 错题解析失败: {e}")

        url = c.transcript_url(exam_id, paper_id, code, start, end)
        (out / f"transcript_{code}_{name}.url.txt").write_text(url, encoding="utf-8")

    print("输出目录:", out)


if __name__ == "__main__":
    main()
