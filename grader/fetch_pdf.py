#!/usr/bin/env python3
"""
透過 Apps Script 分段下載 01_待閱卷 的 PDF（雲端硬碟連接器只能下載 10 MB 以內的檔案，超過的用這個）。

  python3 grader/fetch_pdf.py --base {base} --out {base}.pdf [--site https://report-card-snowy.vercel.app]

需要 Apps Script（docs/gas/Code.gs）已部署含 action=download 的版本。
"""

import argparse
import base64
import json
import urllib.parse
import urllib.request

DEFAULT_SITE = "https://report-card-snowy.vercel.app"


def get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "xuezhu-grader-fetch"})
    with urllib.request.urlopen(req, timeout=300) as res:
        return json.loads(res.read().decode("utf-8"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--site", default=DEFAULT_SITE)
    a = ap.parse_args()
    cfg = get_json(f"{a.site}/api/exam/scan-config")
    if not cfg.get("configured"):
        raise SystemExit("上傳服務尚未設定")
    data, part, parts, size = b"", 0, 1, 0
    while part < parts:
        q = urllib.parse.urlencode({"action": "download", "token": cfg["token"], "base": a.base, "part": part})
        res = get_json(f"{cfg['url']}?{q}")
        if not res.get("ok"):
            raise SystemExit(f"下載失敗：{res.get('error')}（Apps Script 可能還沒部署含 download 的版本）")
        parts, size = int(res["parts"]), int(res["size"])
        data += base64.b64decode(res["data"])
        part += 1
        print(f"第 {part}/{parts} 段")
    if len(data) != size:
        raise SystemExit(f"大小不符：收到 {len(data)}，應為 {size}")
    with open(a.out, "wb") as f:
        f.write(data)
    print(f"已下載 {a.out}（{size} bytes）")


if __name__ == "__main__":
    main()
