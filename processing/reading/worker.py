"""격리 판독 하위 프로세스 입구. 표준 출력에는 JSON 줄(블록들, 마지막에 결과)만 쓴다."""
import json
import resource
import sys
from pathlib import Path

sys.path[0] = str(Path(__file__).resolve().parents[2])  # 패키지 폴더 대신 저장소 루트에서 가져온다

from processing.reading import read_attachment  # noqa: E402


def main(path, name, seconds):
    seconds = float(seconds)
    for limit, value in ((resource.RLIMIT_FSIZE, 256 * 1024 * 1024), (resource.RLIMIT_CPU, int(seconds) + 10),
                         (resource.RLIMIT_AS, 4 * 1024 * 1024 * 1024)):
        try:
            resource.setrlimit(limit, (value, value))
        except (ValueError, OSError):
            pass  # macOS는 RLIMIT_AS를 받지 않는다. 시간 상한은 부모가 따로 지킨다.
    out = sys.stdout

    def emit(block):
        out.write(json.dumps({"block": block}, ensure_ascii=False) + "\n")
        out.flush()

    result = read_attachment(path, name, seconds, emit)
    result.pop("blocks")
    out.write(json.dumps({"result": result}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])
