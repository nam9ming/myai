"""사용: KAKAO_REST_API_KEY=... python3.13 -B -m processing.geocode --notices <시민 목록 응답.json> --output <geocodes.json> [--previous <이전 결과>]"""
import argparse
import json
import os
import sys
from pathlib import Path

from .kakao import build, http_fetch


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="processing.geocode")
    parser.add_argument("--notices", required=True, help="GET /api/v1/citizen/notices 응답 JSON")
    parser.add_argument("--output", required=True)
    parser.add_argument("--previous")
    args = parser.parse_args(argv)
    key = os.environ.get("KAKAO_REST_API_KEY", "")
    if not key:
        print("KAKAO_REST_API_KEY 환경변수가 필요합니다.", file=sys.stderr)
        return 1
    listing = json.loads(Path(args.notices).read_text(encoding="utf-8"))
    notices = listing.get("data", {}).get("notices") if isinstance(listing.get("data"), dict) else listing.get("notices")
    if not isinstance(notices, list):
        print("시민 목록 응답의 data.notices가 필요합니다.", file=sys.stderr)
        return 2
    previous = json.loads(Path(args.previous).read_text(encoding="utf-8")) if args.previous else None
    result = build(notices, http_fetch(key), previous)
    Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    counts = {}
    for entry in result["entries"]:
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
    print(json.dumps({"entries": len(result["entries"]), "statuses": counts}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
