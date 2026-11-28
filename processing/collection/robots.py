"""robots.txt를 받아 원문인지 가르고 기록한다. 원문이면 RFC 9309대로 적용하고, 원문을 받지 못하면 규칙 없이 진행한다.

사용자 결정 2026-11-29: robots.txt 원문을 돌려주지 않는 모든 상황(HTTP 200 밖 상태, 연결 오류·시간 초과,
robots 규칙이 아닌 HTTP 200 본문)에서는 그냥 수집한다. 원문 규칙이 막거나 판단할 수 없으면 멈춘다.
"""

import hashlib
import re
import string
from urllib.parse import quote, urlsplit

from .batch import save_web
from .capture import capture_timestamp, read_capture_file
from .official_web import SourceHTTPError

FILENAME = "robots.txt"
MAX_BYTES = 512 * 1024
NO_RULES = {"rules": [], "delay": 0.0}
USER_AGENT = "yeogi-it/official-source-capture"  # official_web._fetch가 보내는 값과 같다.
_PRODUCT = USER_AGENT.split("/")[0]  # RFC 9309 그룹은 제품 토큰으로 고른다.
_ROBOTS_LINE = re.compile(r"([A-Za-z-]+)[ \t]*:((?:[ \t]|\S)*)")
# 판별은 파서보다 넓게 본다. 주석 밖 어디든 키와 `:`가 있으면 원문으로 보고 엄격한 파서가 판단하게 한다. 잘못 보더라도
# 규칙을 지키는 쪽(멈춤)으로만 틀린다. 키 앞 문자를 정규식으로 맞추지 않아 긴 공백 줄에서도 선형 시간이다(ReDoS 방지).
_RECORD_KEY = re.compile(r"(?:user-agent|allow|disallow|crawl-delay)\s*:", re.I)
# Google 공개 파서가 받아 적용하는 키 앞부분(오타 포함). 이 꼴이 하나라도 보이면 원문으로 보고 엄격한 파서가 멈추게 한다.
_LENIENT_KEYS = ("user-agent", "useragent", "user agent", "allow", "disallow", "dissallow", "dissalow", "disalow",
                 "diasllow", "disallaw", "crawl-delay")
_ZERO_WIDTH = re.compile("[\u00ad\u200b-\u200f\u2060\ufeff]")
# 다섯 자리를 넘으면 sleep 한도를 넘을 수 있다.
_CRAWL_DELAY = re.compile(r"[0-9]{1,5}(?:\.[0-9]+)?")
# official_web._fetch가 연결이 끊기거나 시간이 지나 원문을 받지 못했을 때 내는 문구의 뒷부분이다(앞은 출처 이름).
# HTTP 200의 크기 초과·인코딩·전송 형식·길이 오류는 서버가 원문을 돌려준 것이라 모르는 문구와 같이 멈춘다.
_FETCH_ERRORS = ("응답이 전송 중 중단되었습니다.", "응답의 대기 시간을 초과했습니다.", "응답을 받지 못했습니다.")


def _lines(text: str) -> list[str]:
    # RFC 9309의 줄 끝은 CR·LF, 공백은 SP·HTAB뿐이다.
    return [line.split("#", 1)[0].strip(" \t") for line in re.split(r"\r\n?|\n", text)]


def _record_line(line: str) -> bool:
    """키 뒤 콜론, 또는 Google처럼 콜론 없이 낱말 두 개(`Disallow /`)·전각 콜론·제로폭 문자·키 뒤 글자를 넓게 본다."""
    line = _ZERO_WIDTH.sub("", line).replace("\uff1a", ":")
    if _RECORD_KEY.search(line):
        return True
    if ":" in line:
        key = line.split(":", 1)[0]
    else:
        words = line.split()
        if len(words) != 2:
            return False
        key = words[0]
    return key.strip().lower().startswith(_LENIENT_KEYS)


def robots_text(raw: bytes) -> bool:
    """robots 기록 줄(user-agent·allow·disallow·crawl-delay)이 하나라도 있으면 원문이다.

    HTML 화면처럼 기록 줄이 없으면 원문이 아니다. 기록 줄과 HTML 줄이 섞이면 원문으로 보고 엄격한 파서가 멈추게 한다
    (`<`로 시작한다는 이유로 뒤의 Disallow를 버리지 않는다).
    """
    # UTF-8로 읽히지 않는 바이트(CP949 주석 등)가 있어도 함께 적힌 규칙을 버리지 않는다. 대체 문자로 읽어 기록 줄을 찾고,
    # 원문이면 엄격한 UTF-8 해석이 멈춘다.
    # UTF-16·UTF-32처럼 글자 사이에 NUL이 낀 본문과 헤더 없이 온 gzip 본문도 원문일 수 있어 원문으로 보고 멈춘다.
    if raw[:2] == b"\x1f\x8b":
        return True
    text = raw.replace(b"\x00", b"").decode("utf-8-sig", errors="replace")
    # 줄 전체가 규칙 꼴이 아니어도 키가 맞으면 원문으로 보고 엄격한 파서에 맡긴다.
    return any(_record_line(line) for line in _lines(text))


def robots_rules(raw: bytes) -> dict:
    """RFC 9309대로 적용할 규칙과 Crawl-delay를 읽는다. robotparser는 3.13·3.14마다 결과가 달라 쓰지 않는다."""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("robots.txt를 UTF-8로 읽을 수 없습니다.") from None
    lines = _lines(text)
    groups: list[tuple[set[str], list[tuple[str, str]]]] = []
    ruled = False  # 마지막 그룹에 Allow·Disallow가 있는지. 줄마다 앞 규칙을 다시 훑지 않는다(이차 시간 방지).
    for line in filter(None, lines):
        match = _ROBOTS_LINE.fullmatch(line)
        if match is None:
            raise ValueError("robots.txt에 규칙이 아닌 줄이 있어 허용 여부를 확정할 수 없습니다.")
        key, value = match[1].lower(), match[2].strip()
        if key == "user-agent":
            # `yeogi-it, x`·`* all`은 허용 쪽으로 잘못 판정된다.
            token = re.match(r"\*|[A-Za-z_-]*", value)[0].lower()
            if token in ("*", _PRODUCT) and value.split("/", 1)[0].strip().lower() != token:
                raise ValueError("robots.txt의 User-agent 값을 확정할 수 없습니다.")
            # Allow·Disallow 뒤에 나온 user-agent 줄만 새 그룹을 연다. Crawl-delay는 RFC 9309의 규칙이 아니다.
            if not groups or ruled:
                groups.append((set(), []))
                ruled = False
            groups[-1][0].add(value.split("/", 1)[0].strip().lower())
        elif key in ("allow", "disallow", "crawl-delay") and groups:
            groups[-1][1].append((key, value))
            ruled = ruled or key != "crawl-delay"
        elif groups and re.match(r"allow|dis|diasl", key):
            # 오타(`Disalow` 등)를 건너뛰면 막힌 주소를 허용한다.
            raise ValueError("robots.txt에 확정할 수 없는 Allow·Disallow 줄이 있습니다.")
    if any(lines) and not groups:
        raise ValueError("robots.txt에 User-agent 줄이 없어 허용 여부를 확정할 수 없습니다.")
    # 이름이 맞는 그룹이 없을 때만 `*` 그룹을 따르고, 맞는 그룹이 여럿이면 규칙을 합친다.
    chosen = [rules for agents, rules in groups if _PRODUCT in agents] or [
        rules for agents, rules in groups if "*" in agents]
    rules = [rule for group in chosen for rule in group]
    if any(key != "crawl-delay" and value and value[0] not in "/*" for key, value in rules):
        raise ValueError("robots.txt의 Allow·Disallow 값이 경로 형식이 아닙니다.")
    delays = [value for key, value in rules if key == "crawl-delay"]
    if any(_CRAWL_DELAY.fullmatch(value) is None for value in delays):
        raise ValueError("robots.txt의 Crawl-delay를 읽을 수 없어 요청 간격을 확정할 수 없습니다.")
    return {"rules": [(key == "allow", value) for key, value in rules if key != "crawl-delay" and value],
            "delay": max(map(float, delays), default=0.0)}


def _matches(pattern: str, path: str) -> bool:
    """`*`는 아무 글자열, 끝의 `$`는 주소 끝이다. 정규식 역추적 없이 조각을 왼쪽부터 찾는다."""
    anchored = pattern.endswith("$")
    first, *rest = (pattern[:-1] if anchored else pattern).split("*")
    if not path.startswith(first):
        return False
    position = len(first)
    for index, part in enumerate(rest):
        if anchored and index == len(rest) - 1:
            return path.endswith(part) and len(path) - len(part) >= position
        position = path.find(part, position)
        if position < 0:
            return False
        position += len(part)
    return not anchored or position == len(path)


def _verdict(rules: list[tuple[bool, str]], path: str) -> bool:
    return max(((len(pattern), allow) for allow, pattern in rules if _matches(pattern, path)), default=(0, True))[1]


def _decode(value: str, plain) -> str:
    """비ASCII는 인코딩하고 `plain` 글자만 풀며 남은 `%XX`는 대문자로 맞춘다."""
    return re.sub("%[0-9A-Fa-f]{2}", lambda m: c if (c := chr(int(m[0][1:], 16))) in plain else m[0].upper(),
                  quote(value, safe=string.punctuation))


def allowed(rules: dict, url: str) -> bool:
    """가장 긴 일치, 같은 길이면 Allow. RFC 9309대로 비예약 글자만 풀고(`%2A`·`%24`는 글자), `*`·`$` 밖을 다 풀어 막혀도 막힌다."""
    parts = urlsplit(url)
    path = parts.path + ("?" + parts.query if parts.query else "")
    return all(_verdict([(allow, _decode(pattern, plain)) for allow, pattern in rules["rules"]], _decode(path, plain))
               for plain in (string.ascii_letters + string.digits + "-._~", set(map(chr, range(128))) - set("*$")))


def _classify(raw: bytes, check_url: str) -> tuple[str, dict | None, str | None]:
    """받은 본문의 (상태, 진행 규칙 또는 멈춤 None, 판단 불가 문구)."""
    if not robots_text(raw):
        return "not_robots", NO_RULES, None
    try:
        rules = robots_rules(raw)
    except ValueError as error:
        return "parse_failed", None, str(error)
    return ("allowed", rules, None) if allowed(rules, check_url) else ("disallowed", None, None)


def fetch_rules(directory: int, fetch, *, url: str, source: str, check_url: str) -> tuple[dict, dict | None]:
    """robots.txt를 받아 기록하고 (기록, 따를 규칙)을 돌려준다. 규칙이 None이면 멈춘다. `source`는 fetch의 출처 이름이다."""
    entry = {"source_url": url}
    try:
        raw = fetch()
    except SourceHTTPError as error:  # 리디렉션·4xx·429·5xx 모두 원문이 없다.
        entry.update(status="unavailable", error=str(error), http_status=error.status)
        return entry, NO_RULES
    except ValueError as error:
        known = str(error) in [f"{source} {suffix}" for suffix in _FETCH_ERRORS]
        entry.update(status="unavailable" if known else "fetch_failed", error=str(error))
        return entry, NO_RULES if known else None
    entry.update(save_web(directory, FILENAME, raw))
    state, rules, error = _classify(raw, check_url)
    entry.update(status=state, **({"error": error} if error else {}))
    return entry, rules


def verify_rules(directory: int, entry: object, *, url: str, source: str, check_url: str) -> dict | None:
    """기록과 보관 원본에서 robots 상태·키·오류 문구·해시를 다시 내 대조하고, 수집이 따른 규칙(멈췄으면 None)을 돌려준다."""
    mismatch = ValueError(f"{source} 기록이 원본과 다릅니다.")
    if not isinstance(entry, dict) or entry.get("source_url") != url:
        raise mismatch
    error, code = entry.get("error"), entry.get("http_status")
    if "file" in entry:
        if entry["file"] != FILENAME:
            raise mismatch
        capture_timestamp(entry.get("fetched_at"))
        raw = read_capture_file(directory, FILENAME, MAX_BYTES)
        if entry.get("sha256") != hashlib.sha256(raw).hexdigest():
            raise ValueError(f"{source} 원본 해시가 수집 기록과 다릅니다.")
        state, rules, expected = _classify(raw, check_url)
        keys = {"source_url", "file", "sha256", "fetched_at", "status"} | ({"error"} if expected else set())
    elif "http_status" in entry:
        if type(code) is not int or not 100 <= code <= 999 or code == 200:
            raise mismatch
        state, rules, expected = "unavailable", NO_RULES, str(SourceHTTPError(code, source))
        keys = {"source_url", "status", "error", "http_status"}
    else:
        # HTTP 오류는 fetch_rules가 http_status와 함께 남긴다. 그 꼴이나 빈 문구인 fetch_failed는 받지 않는다.
        if not isinstance(error, str) or not error or re.search(r"HTTP 응답 오류\(\d+\)\.$", error):
            raise mismatch
        known = error in [f"{source} {suffix}" for suffix in _FETCH_ERRORS]
        state, rules, expected = ("unavailable", NO_RULES, error) if known else ("fetch_failed", None, error)
        keys = {"source_url", "status", "error"}
    if set(entry) != keys or entry.get("status") != state or error != expected:
        raise mismatch
    return rules
