"""첨부 하나를 격리 판독해 JSON으로 출력한다. 종료 0은 ok, 2는 그 밖의 판독 상태, 1은 입력 오류."""
import argparse
import json
import sys
from pathlib import Path

from . import DEFAULT_SECONDS, read_isolated


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m processing.reading", description="공지 첨부 판독")
    parser.add_argument("file", help="읽을 첨부 파일")
    parser.add_argument("--name", help="원래 첨부 이름(확장자 대조용). 기본값은 파일 이름")
    parser.add_argument("--seconds", type=float, default=DEFAULT_SECONDS, help="파일 하나의 시간 상한(초)")
    args = parser.parse_args(argv)
    if not Path(args.file).is_file():
        print(f"파일이 없습니다: {Path(args.file).name}", file=sys.stderr)  # 전체 경로는 남기지 않는다
        return 1
    result = read_isolated(args.file, args.name, args.seconds)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=1)
    sys.stdout.write("\n")
    return 0 if result["status"] == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
