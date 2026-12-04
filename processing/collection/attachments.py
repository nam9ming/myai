"""운영 시민 공지가 가리키는 원문 게시글의 첨부를 모두 내려받아 보관하고 공지·원문·첨부 연결 목록과 형식 보고서를 만든다.

collect: 공개 API의 공지·원문 목록을 받아 원문 페이지마다 기존 파서(없거나 거부하면 범용 링크 추출)로 첨부를 뽑고,
허용 호스트의 첨부·본문 이미지를 순차로 내려받아 SHA-256 이름으로 한 번만 저장한다. 부모 HTML도 함께 보관한다.
complete: robots가 막았거나 HTTP로 받지 못한(401·403·HTML 화면) 첨부는 헤드리스 Chrome(Selenium)으로,
주소를 만들 수 없는 스크립트 링크는 원문 페이지에서 눌러, 8MiB를 넘은 첨부는 50MiB 한도로 다시 받는다.
report: manifest.jsonl을 읽어 형식별 건수·크기·불일치·실패와 기대 해시 대조 결과를 쓴다.
내려받은 파일은 형식 판정만 하고 열거나 실행하지 않는다(압축은 항목 이름과 형식 표식 파일만 읽는다).
"""

import base64
from collections import Counter, defaultdict
from datetime import UTC, datetime
import hashlib
from html.parser import HTMLParser
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import sys
import time
from urllib.parse import parse_qs, unquote, unquote_plus, urljoin, urlsplit, urlunsplit
from zipfile import BadZipFile, ZipFile
import zlib

from . import robots
from .__main__ import decode_input
from .cli import CollectionArguments
from .edu_courses import parse_course_detail
from .gosi_notices import _download_url, parse_gosi_attachments
from .libraries import parse_board_media, parse_library_media
from .media import HWPX_MIME, SIGNATURES
from .official_web import BOARDS, DETAIL_MAX_BYTES, OFFICIAL_ORIGIN, SourceHTTPError, _fetch
from .welfare_api import parse_detail as parse_welfare_detail

API_URL = "https://noctide.dev/api/v1/citizen/notices"
PAGE_HOSTS = frozenset({"www.anseong.go.kr", "reservation.anseong.go.kr"})
# 복지로 상세 화면은 스크립트로 그려지므로 보관한 복지 API 상세의 서식·자료 주소를 첨부로 받는다(2026-12-05 지시).
WELFARE_HOST = "www.bokjiro.go.kr"
FILE_HOSTS = frozenset({"www.anseong.go.kr", "eminwon.anseong.go.kr", WELFARE_HOST})
INTERVAL = 0.8  # 요청 사이 간격(초). 요청은 하나씩 순서대로 보낸다.
BROWSER_INTERVAL = 1.5  # 브라우저 요청 사이 간격(초). 브라우저도 한 번에 하나만 연다.
RETRIES = 2
MAX_BYTES = DETAIL_MAX_BYTES  # 기존 매체 보관 한도(파일당 8MiB)를 따른다.
ZIP_ENTRY_LIMIT = 500  # manifest에 남길 ZIP 항목 이름 수 한도
LARGE_MAX_BYTES = 50 * 1024 * 1024  # 8MiB를 넘은 첨부만 보완 단계에서 이 한도로 다시 받는다(2026-12-05 지시).
EVENT_API_PATH = "/api/v1/event/program/list.do"
_KINDS = {
    "/portal/saeol/gosiView.do": "gosi",
    "/library/bbs/view.do": "library",
    "/edu/portal/edu/eduLctre/eduLctreView.do": "edu-course",
    "/event/program/popup/detail.do": "event-detail",
    EVENT_API_PATH: "event-api",
    "/depart/roadConstruction/view.do": "road-works",
    "/youth/policy/view.do": "youth-policy",
    "/library/activity/program/view.do": "library-program",
    "/arthall/concert/view.do": "arthall",
    **{f"{info.prefix}/view.do": key for key, info in BOARDS.items()},
}


def page_kind(url: str) -> str:
    """원문 주소의 게시판·페이지 종류. 안성시 누리집 밖은 호스트 이름을 쓴다."""
    parts = urlsplit(url)
    if parts.hostname != "www.anseong.go.kr":
        return parts.hostname or "unknown"
    return _KINDS.get(parts.path, "other")


# --- 형식 판정 ---

_IMAGE_MAGIC = (("png", SIGNATURES["png"]), ("jpeg", SIGNATURES["jpeg"]), ("gif", b"GIF87a"), ("gif", b"GIF89a"),
                ("tiff", b"II*\x00"), ("tiff", b"MM\x00*"), ("bmp", b"BM"))
# OLE 복합 문서는 HWP5·DOC·XLS·PPT가 같은 서명을 쓴다. HWP5는 FileHeader 스트림의 문구로, 나머지는 스트림 이름으로 가른다.
_OLE_MARKS = (("hwp", b"HWP Document File"), ("doc", "WordDocument".encode("utf-16-le")),
              ("xls", "Workbook".encode("utf-16-le")), ("ppt", "PowerPoint Document".encode("utf-16-le")))
_OOXML = (("word/", "docx"), ("xl/", "xlsx"), ("ppt/", "pptx"))
_EXTENSION_ALIASES = {"jpg": "jpeg", "jpe": "jpeg", "tif": "tiff"}
_SIZE_SUFFIX = re.compile(r"\s*\[[^\]]*\]\s*$")


def _zip_format(raw: bytes) -> str:
    try:
        with ZipFile(BytesIO(raw)) as package:
            names = package.namelist()
            if "mimetype" in names:
                entry = package.getinfo("mimetype")
                mime = package.read(entry).strip() if entry.file_size <= 256 else b""
                if mime == HWPX_MIME:
                    return "hwpx"
                if mime.startswith(b"application/vnd.oasis.opendocument."):
                    return "odf"
            if "[Content_Types].xml" in names:
                return next((fmt for prefix, fmt in _OOXML if any(name.startswith(prefix) for name in names)), "ooxml")
            return "zip"
    except (BadZipFile, KeyError, RuntimeError, ValueError, EOFError, NotImplementedError, OSError, zlib.error):
        return "zip_broken"


def detect_format(raw: bytes) -> str:
    """파일 머리(매직 바이트)와 컨테이너 표식으로 형식을 정한다."""
    if not raw:
        return "empty"
    if raw.startswith(SIGNATURES["pdf"]):
        return "pdf"
    if raw.startswith(SIGNATURES["hwp"]):
        return next((fmt for fmt, mark in _OLE_MARKS if mark in raw), "ole")
    if raw.startswith(b"PK\x03\x04"):
        return _zip_format(raw)
    for fmt, mark in _IMAGE_MAGIC:
        if raw.startswith(mark):
            return fmt
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    head = raw[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    if head.startswith((b"<!doctype html", b"<html")) or b"<html" in head:
        return "html"
    if head.startswith(b"<?xml"):
        return "hwpml" if b"<hwpml" in head else "xml"
    return "unknown"


def name_format(name: str | None) -> str | None:
    """게시판 표기·응답 머리의 파일 이름 확장자. 게시판이 붙이는 크기 표시(`[12 KByte]`)는 뗀다."""
    if not name:
        return None
    stem, dot, extension = _SIZE_SUFFIX.sub("", name).rpartition(".")
    extension = extension.strip().lower()
    if not dot or not stem.strip() or re.fullmatch(r"[a-z0-9]{1,5}", extension) is None:
        return None
    return _EXTENSION_ALIASES.get(extension, extension)


def disposition_name(value: str | None) -> str | None:
    """Content-Disposition의 파일 이름. 퍼센트 인코딩(공백 `+`)과 UTF-8 원바이트(latin-1로 읽힌 값)를 푼다."""
    if not value:
        return None
    match = re.search(r"filename\*\s*=\s*utf-8''([^;]+)", value, re.I)
    if match:
        return unquote(match[1].strip()) or None
    match = re.search(r'filename\s*=\s*(?:"([^"]*)"|([^;]+))', value, re.I)
    if match is None:
        return None
    name = (match[1] if match[1] is not None else match[2]).strip()
    if "%" in name:
        return unquote_plus(name) or None
    for encoding in ("utf-8", "cp949"):
        try:
            return name.encode("latin-1").decode(encoding) or None
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return name or None


# --- 첨부 후보 추출 ---

_DOWN_FILE = re.compile(r"fn_egov_downFile\(\s*'([0-9A-Za-z]{1,128})'\s*,\s*'([0-9A-Za-z]{1,128})'\s*\)")
_GO_DOWNLOAD = re.compile(r"goDownload\('([^']*)',\s*'([^']*)',\s*'([^']*)'\)")


class _LinkParser(HTMLParser):
    """기존 파서가 없거나 거부한 페이지의 범용 추출. 기존 파서와 같은 내려받기 스크립트 형식만 주소로 만든다."""

    def __init__(self, page_url: str):
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.context = "/edu" if urlsplit(page_url).path.startswith("/edu/") else ""
        self.items: list[dict] = []
        self.seen: set[tuple[str, str]] = set()
        self.anchor: tuple[str | None, list[str]] | None = None

    def _add(self, kind: str, url: str | None, label: str | None) -> None:
        if url is not None:
            if (kind, url) in self.seen:
                return
            self.seen.add((kind, url))
        self.items.append({"kind": kind, "source_url": url, "label": label})

    def _link(self, values: dict) -> tuple[str | None] | None:
        script = " ".join(value for value in (values.get("onclick"), values.get("href")) if value)
        if match := _DOWN_FILE.search(script):
            return (f"{OFFICIAL_ORIGIN}{self.context}/cmm/fms/FileDown.do?atchFileId={match[1]}&fileSn={match[2]}",)
        if match := _GO_DOWNLOAD.search(script):
            return (_download_url(match.groups()),)
        href = values.get("href") or ""
        if "/cmm/fms/FileDown.do?" in href:
            return (urljoin(self.page_url, href),)
        return None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "img" and "imgView.do?" in (values.get("src") or ""):
            self._add("image", urljoin(self.page_url, values["src"]), " ".join((values.get("alt") or "").split()) or None)
        elif tag == "a" and self.anchor is None and (link := self._link(values)) is not None:
            self.anchor = (link[0], [])

    def handle_data(self, data):
        if self.anchor is not None:
            self.anchor[1].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor is not None:
            url, parts = self.anchor
            self.anchor = None
            self._add("attachment", url, " ".join("".join(parts).split()) or None)


def generic_media(text: str, page_url: str) -> list[dict]:
    parser = _LinkParser(page_url)
    parser.feed(text)
    parser.close()
    return parser.items


def _strict_parser(kind: str, query: dict):
    """기존 수집기의 엄격한 매체·첨부 파서. 이 종류에 파서가 없으면 None."""
    if kind == "gosi":
        return lambda text: parse_gosi_attachments(text, notice_id=query.get("notAncmtMgtNo", ""))
    if kind == "library":
        return lambda text: parse_library_media(text, notice_id=query.get("bIdx", ""))
    if kind == "edu-course":
        return lambda text: [{"kind": item["kind"], "source_url": item["url"], "label": item["label"]}
                             for item in parse_course_detail(text, course_id=query.get("eduLctreNo", ""))["media"]]
    if kind in BOARDS:
        return lambda text: parse_board_media(text, board=kind, notice_id=query.get("bIdx", ""))
    return None


def _event_detail(raw: bytes) -> list[dict]:
    """행사 팝업 상세 JSON의 첨부(attachId·attachFileSn)는 게시판과 같은 FileDown 주소로 받는다."""
    row = json.loads(raw)
    if not isinstance(row, dict):
        raise ValueError("행사 상세 JSON이 객체가 아닙니다.")
    attach, serial = row.get("attachId"), row.get("attachFileSn")
    if not attach:
        return []
    valid = all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{1,128}", value) for value in (attach, serial))
    url = f"{OFFICIAL_ORIGIN}/cmm/fms/FileDown.do?atchFileId={attach}&fileSn={serial}" if valid else None
    return [{"kind": "attachment", "source_url": url, "label": None}]


def _welfare_detail(raw: bytes, url: str) -> list[dict]:
    """보관한 복지 API 상세의 서식·자료(basfrmList)를 첨부로 본다. 원문 주소의 서비스 ID와 상세가 같아야 한다."""
    service = parse_qs(urlsplit(url).query).get("wlfareInfoId", [""])[0]
    entries = parse_welfare_detail(raw, service_id=service)["related"]["basfrmList"]
    return [{"kind": "attachment", "source_url": entry["fields"]["wlfareInfoReldCn"],
             "label": entry["fields"]["wlfareInfoReldNm"]} for entry in entries]


def _same(a: object, b: object) -> bool:
    return isinstance(a, str) and isinstance(b, str) and " ".join(a.split()) == " ".join(b.split())


def _event_api(raw: bytes, title: str | None, all_rows: list[dict]) -> list[dict]:
    """행사 API 목록은 여러 행사를 담으므로 원문 제목과 같은 행을 그 쪽에서, 없으면 보관한 전체 쪽에서 찾는다."""
    rows = json.loads(raw).get("list")
    if not isinstance(rows, list):
        raise ValueError("행사 API 목록 형식이 아닙니다.")
    for pool in (rows, all_rows):
        matched = [row for row in pool if isinstance(row, dict) and _same(row.get("TITLE"), title)]
        # 같은 제목의 반복 행사(야시장 등)는 행을 하나로 정할 수 없어도 첨부가 모두 같으면 결과가 같다.
        if matched and len({(row.get("ATTACH_ID"), row.get("THUMBNAIL")) for row in matched}) == 1:
            break
    else:
        raise ValueError(f"행사 API 보관 목록에서 제목이 같은 행사를 하나로 정할 수 없습니다({len(matched)}건).")
    row = matched[0]
    if not row.get("ATTACH_ID"):
        return []
    thumbnail = row.get("THUMBNAIL")
    prefix = f"{OFFICIAL_ORIGIN}/api/v1/event/image/view.do?attachId="
    url = thumbnail if isinstance(thumbnail, str) and thumbnail.startswith(prefix) else None
    return [{"kind": "attachment", "source_url": url, "label": None}]


def page_media(url: str, raw: bytes, *, title: str | None = None,
               event_rows: list[dict] = ()) -> tuple[str, list[dict], str | None]:
    """(사용한 파서, 첨부 후보, 기존 파서 거부 사유). 기존 파서가 거부하면 범용 추출로 대신하고 사유를 남긴다."""
    kind = page_kind(url)
    if kind == "event-api":
        return kind, _event_api(raw, title, list(event_rows)), None
    if kind == "event-detail":
        return kind, _event_detail(raw), None
    if kind == WELFARE_HOST:
        return "welfare-api", _welfare_detail(raw, url), None
    text, _ = decode_input(raw, "원문 페이지")
    strict = _strict_parser(kind, {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()})
    failure = None
    if strict is not None:
        try:
            return kind, [{"kind": item["kind"], "source_url": item["source_url"], "label": item["label"]}
                          for item in strict(text)], None
        except ValueError as error:
            failure = str(error)
    return "generic", generic_media(text, url), failure


# --- 요청 ---

class RejectedURL(ValueError):
    """Python과 브라우저의 해석이 갈릴 수 있는 표기이거나 허용 밖 호스트인 주소."""


class RejectedHost(ValueError):
    """브라우저가 허용 밖 호스트로 이동했거나 내려받은 파일의 출처를 확인할 수 없음."""


# 역슬래시·제어 문자·공백·ASCII 밖 글자는 브라우저가 Python과 다르게 풀 수 있어 받지 않는다(예: `https://a\@b/`).
_UNSAFE_URL = re.compile(r"[^\x21-\x7e]|\\")


def checked_url(url: object, hosts: frozenset[str]) -> str:
    """허용 호스트의 https 주소만 받아 검사한 scheme·host·path·query로 다시 조립한다(userinfo·포트·조각 없음)."""
    if not isinstance(url, str) or _UNSAFE_URL.search(url):
        raise RejectedURL("주소에 역슬래시·공백·제어 문자 등 해석이 갈릴 수 있는 글자가 있습니다.")
    parts = urlsplit(url)
    if parts.scheme != "https" or "@" in parts.netloc or parts.netloc != parts.hostname:
        raise RejectedURL("https가 아니거나 사용자 정보·포트가 든 주소입니다.")
    if parts.hostname not in hosts:
        raise RejectedURL(f"허용하지 않는 호스트입니다({parts.hostname}).")
    return urlunsplit(("https", parts.hostname, parts.path or "/", parts.query, ""))


def fetch_url(url: str, received: dict, limit: int) -> bytes:
    parts = urlsplit(checked_url(url, PAGE_HOSTS | FILE_HOSTS | {urlsplit(API_URL).hostname}))
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return _fetch("GET", path, None, limit, host=parts.hostname, source=parts.hostname, received=received,
                  max_bytes=LARGE_MAX_BYTES)


def _request(fetch, url: str, received: dict, sleep, limit: int = MAX_BYTES) -> bytes:
    """연결 실패·시간 초과·HTTP 5xx만 최대 2회 다시 요청한다."""
    for attempt in range(RETRIES + 1):
        sleep(INTERVAL if attempt == 0 else INTERVAL * 3)
        received.clear()
        try:
            return fetch(url, received, limit)
        except SourceHTTPError as error:
            if error.status < 500 or attempt == RETRIES:
                raise
        except ValueError as error:
            if not str(error).endswith(robots._FETCH_ERRORS) or attempt == RETRIES:
                raise
    raise AssertionError("unreachable")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# --- robots·개인정보 표시 ---

def _robots_rules(raw: bytes) -> dict | None:
    return robots.robots_rules(raw) if robots.robots_text(raw) else None


def _robots(fetch, host: str, out: Path, sleep) -> dict | None:
    """robots.txt 원문이면 규칙, 원문을 받지 못하면 None(규칙 없이 진행, 2026-11-29 사용자 결정, robots.py 참고)."""
    try:
        raw = _request(fetch, f"https://{host}/robots.txt", {}, sleep)
    except ValueError:
        return None
    (out / "robots").mkdir(mode=0o700, exist_ok=True)
    (out / "robots" / f"{host}.txt").write_bytes(raw)
    return _robots_rules(raw)


def _saved_robots(out: Path, host: str) -> dict | None:
    path = out / "robots" / f"{host}.txt"
    return _robots_rules(path.read_bytes()) if path.exists() else None


def robots_verdict(rules: dict[str, dict | None], url: str | None) -> str | None:
    """allowed·disallowed, robots.txt 원문을 받지 못한 호스트는 unavailable. 확인하지 않은 호스트는 None."""
    host = urlsplit(url).hostname if url else None
    if host not in rules:
        return None
    if rules[host] is None:
        return "unavailable"
    return "allowed" if robots.allowed(rules[host], url) else "disallowed"


# 파일 이름·게시판 표기·원문 제목에 보이는 낱말만 본다. 내용은 열지 않는다.
_PERSONAL = re.compile(r"공시송달|명단|개인정보|주민등록|체납|압류|합격자|당첨자|반송")


def personal_data_suspected(row: dict) -> bool:
    return any(isinstance(row.get(key), str) and _PERSONAL.search(row[key])
               for key in ("label", "server_filename", "source_title", "notice_title"))


# --- 내려받기 ---

def _result(method: str, limit: int) -> dict:
    return {"fetch_method": method, "size_limit": limit, "collected_at": _now(), "status": "failed", "reason": None,
            "file": None, "bytes": None, "sha256": None, "server_filename": None, "content_type": None,
            "format_by_header": None}


def zip_entries(raw: bytes) -> list[str] | None:
    """압축을 풀지 않고 항목 이름만 읽는다. UTF-8 표시가 없는 이름은 cp437로 읽힌 CP949로 보고 되돌린다."""
    try:
        with ZipFile(BytesIO(raw)) as package:
            infos = package.infolist()
    except (BadZipFile, ValueError, EOFError, OSError):
        return None
    names = []
    for info in infos[:ZIP_ENTRY_LIMIT]:
        name = info.filename
        if not info.flag_bits & 0x800:
            try:
                name = name.encode("cp437").decode("cp949")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
        names.append(name)
    return names


def _store(out: Path, raw: bytes, result: dict) -> dict:
    digest = hashlib.sha256(raw).hexdigest()
    fmt = detect_format(raw)
    result.update(sha256=digest, bytes=len(raw), format_by_header=fmt)
    if fmt == "zip":
        result["zip_entries"] = zip_entries(raw)
    if fmt in ("html", "empty"):
        result["reason"] = "첨부 대신 HTML 화면을 받았습니다." if fmt == "html" else "빈 응답입니다."
        return result
    relative = f"files/{digest}.{fmt}"
    if not (out / relative).exists():  # 같은 SHA-256은 한 번만 저장한다.
        (out / relative).write_bytes(raw)
    result.update(status="saved", file=relative)
    return result


def _download(fetch, url: str, out: Path, sleep, limit: int = MAX_BYTES) -> dict:
    received: dict = {}
    result = _result("http", limit)
    try:
        raw = _request(fetch, url, received, sleep, limit)
    except SourceHTTPError as error:
        result["reason"] = f"HTTP {error.status}"
        return result
    except ValueError as error:
        if str(error).endswith("허용 크기를 초과했습니다."):
            result["status"] = "too_large"
            result["bytes"] = int(received["content-length"]) if received.get("content-length", "").isdigit() else None
        result["reason"] = str(error)
        return result
    finally:
        result["server_filename"] = disposition_name(received.get("content-disposition"))
        result["content_type"] = received.get("content-type")
    result["final_url"] = checked_url(url, FILE_HOSTS)  # 리디렉션을 따르지 않으므로 요청 주소가 최종 주소다.
    return _store(out, raw, result)


def _browser_fetch(call, method: str, out: Path, sleep, limit: int) -> dict:
    """브라우저로 받은 파일도 간격·한도·해시·형식 판정을 HTTP와 같게 한다."""
    result = _result(method, limit)
    sleep(BROWSER_INTERVAL)
    try:
        got = call(limit)
    except ValueError as error:
        if isinstance(error, (RejectedHost, RejectedURL)):
            result["status"] = "rejected_host" if isinstance(error, RejectedHost) else "rejected_url"
        elif str(error).endswith("허용 크기를 초과했습니다."):
            result["status"] = "too_large"
        result["reason"] = str(error)
        return result
    except OSError as error:  # 내려받기 폴더 읽기 실패가 나머지 보완 수집을 멈추지 않게 한다.
        result["reason"] = f"{type(error).__name__}: {error}"
        return result
    # 브라우저가 확인한 실제 출처 주소. 허용 호스트 밖이면 ChromeDownloader가 RejectedHost로 버린다.
    final = urlsplit(got.get("final_url") or "")
    if final.scheme != "https" or final.hostname not in FILE_HOSTS:
        result.update(status="rejected_host", reason=f"내려받은 파일의 출처가 허용 밖입니다({final.hostname}).")
        return result
    result["final_url"] = got["final_url"]
    result["server_filename"] = disposition_name(got.get("disposition")) or got.get("filename")
    result["content_type"] = got.get("content_type")
    return _store(out, got["raw"], result)


def _outcome_fields(label: str | None, outcome: dict) -> dict:
    server_name = outcome.get("server_filename")
    by_name = name_format(label) or name_format(server_name)
    by_header = outcome.get("format_by_header")
    return {"status": outcome["status"], "reason": outcome.get("reason"), "fetch_method": outcome.get("fetch_method"),
            "size_limit": outcome.get("size_limit"), "file": outcome.get("file"), "bytes": outcome.get("bytes"),
            "sha256": outcome.get("sha256"), "server_filename": server_name, "content_type": outcome.get("content_type"),
            "format_by_extension": by_name, "format_by_header": by_header,
            "format_match": None if by_name is None or by_header is None else by_name == by_header,
            "final_url": outcome.get("final_url"), "zip_entries": outcome.get("zip_entries"),
            "collected_at": outcome.get("collected_at")}


# --- 수집 ---

def _sources(document: dict, extra_urls: list[str]) -> list[dict]:
    data = document["data"]
    by_version = {source["document_version_id"]: source for source in data["sources"]}
    entries = []
    for notice in data["notices"]:
        for version in notice["source_version_ids"]:
            source = by_version[version]
            entries.append({"origin": "public", "event_id": notice["event_id"], "notice_title": notice["title"],
                            "document_version_id": version, "document_id": source["document_id"],
                            "source_title": source.get("title"), "official_url": source["official_url"]})
    entries += [{"origin": "extra", "event_id": None, "notice_title": None, "document_version_id": None,
                 "document_id": None, "source_title": None, "official_url": url} for url in extra_urls]
    return entries


def _event_archive(directory: Path) -> tuple[dict[int, Path], list[dict]]:
    pages = {int(path.stem.removeprefix("page-")): path for path in directory.glob("page-*.json")
             if re.fullmatch(r"page-[1-9][0-9]*", path.stem)}
    rows = [row for path in pages.values() for row in json.loads(path.read_bytes()).get("list", [])]
    return pages, rows


def _archive_path(kind: str, url: str, event_pages: dict[int, Path], welfare_archive: Path | None) -> Path | None:
    """apiKey가 필요하거나 스크립트로 그려지는 원문은 공개본을 만든 보관 원본(행사 API 쪽·복지 API 상세)을 읽는다."""
    query = parse_qs(urlsplit(url).query)
    if kind == "event-api":
        number = query.get("currentPage", [""])[0]
        return event_pages.get(int(number)) if number.isdigit() else None
    service = query.get("wlfareInfoId", [""])[0]
    if welfare_archive is None or re.fullmatch(r"WLF[0-9]{8}", service) is None:
        return None
    path = welfare_archive / f"detail-{service}.xml"
    return path if path.is_file() else None


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    """다른 작업이 읽는 중에도 반쯤 쓴 파일이 보이지 않게 임시 파일에 쓴 뒤 바꿔 넣는다."""
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        handle.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    temporary.replace(path)


def read_manifest(out: Path) -> list[dict]:
    return [json.loads(line) for line in (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]


def _parse_entry(entry: dict, page: dict, event_rows: list[dict]) -> dict:
    result = {"parser": None, "parser_error": None, "items": [], "error": None}
    if "raw" in page:
        try:
            result["parser"], result["items"], result["parser_error"] = page_media(
                entry["official_url"], page["raw"], title=entry["source_title"], event_rows=event_rows)
        except Exception as error:  # 한 원문의 해석 실패가 나머지 수집을 멈추지 않게 사유만 남긴다.
            result["error"] = f"{type(error).__name__}: {error}"
    return result


def _fetch_items(items: list[dict], downloads: dict[str, dict], rules: dict, fetch, out: Path, sleep, log) -> None:
    """본문 이미지도 같은 규칙으로 받는다. robots가 막은 주소는 `complete` 단계로 넘긴다."""
    for item in items:
        url = item["source_url"]
        if url is None or url in downloads:
            continue
        if urlsplit(url).hostname not in FILE_HOSTS:
            downloads[url] = {"status": "skipped_host"}
            continue
        try:
            checked_url(url, FILE_HOSTS)
        except RejectedURL as error:
            downloads[url] = {"status": "rejected_url", "reason": str(error)}
            continue
        if robots_verdict(rules, url) == "disallowed":
            downloads[url] = {"status": "skipped_robots"}
        else:
            downloads[url] = _download(fetch, url, out, sleep)
            log(f"첨부 {len(downloads)}: {downloads[url]['status']} {downloads[url]['format_by_header']}")


def _entry_rows(entry: dict, page: dict, result: dict, downloads: dict[str, dict], rules: dict) -> list[dict]:
    base = {**entry, "board": page["board"], "page_status": page["status"], "page_file": page["file"],
            "parser": result["parser"], "parser_error": result["parser_error"]}
    if not result["items"]:
        status = (page["status"] if page["status"] not in ("fetched", "archived")
                  else "parse_failed" if result["error"] else "no_attachments")
        row = {**base, "attachment_index": None, "status": status, "reason": result["error"] or page["reason"],
               "fetch_method": None, "robots": None, "collected_at": page["fetched_at"]}
        return [{**row, "personal_data_suspected": personal_data_suspected(row)}]
    rows = []
    for index, item in enumerate(result["items"], 1):
        url = item["source_url"]
        outcome = {"status": "no_url"} if url is None else downloads[url]
        row = {**base, "attachment_index": index, "kind": item["kind"], "label": item["label"],
               "label_format": name_format(item["label"]), "source_url": url,
               "robots": robots_verdict(rules, url), **_outcome_fields(item["label"], outcome)}
        rows.append({**row, "personal_data_suspected": personal_data_suspected(row)})
    return rows


def _archived_page(url: str, kind: str, path: Path | None) -> dict:
    page = {"official_url": url, "board": kind, "status": "archived" if path else "page_failed",
            "reason": None if path else "보관 원본이 없습니다.", "file": str(path) if path else None, "sha256": None,
            "fetched_at": None}
    if path:
        page["raw"] = path.read_bytes()
        page["sha256"] = hashlib.sha256(page["raw"]).hexdigest()
    return page


def collect(out: Path, document_raw: bytes, *, event_archive: Path, welfare_archive: Path | None = None,
            extra_urls: list[str] = (), fetch=fetch_url, sleep=time.sleep, log=lambda message: None) -> dict:
    document = json.loads(document_raw)
    for name in ("", "pages", "files"):
        (out / name).mkdir(mode=0o700, parents=True, exist_ok=True)
    (out / "notices.json").write_bytes(document_raw)
    started = _now()
    entries = _sources(document, list(extra_urls))
    rules = {host: _robots(fetch, host, out, sleep) for host in sorted(PAGE_HOSTS | FILE_HOSTS)}
    archive_pages, event_rows = _event_archive(event_archive)

    pages: dict[str, dict] = {}
    for url in dict.fromkeys(entry["official_url"] for entry in entries):
        kind, host = page_kind(url), urlsplit(url).hostname
        if kind in ("event-api", WELFARE_HOST):
            pages[url] = _archived_page(url, kind, _archive_path(kind, url, archive_pages, welfare_archive))
            continue
        page = {"official_url": url, "board": kind, "status": None, "reason": None, "file": None, "sha256": None,
                "fetched_at": None}
        pages[url] = page
        if host not in PAGE_HOSTS:
            page["status"] = "page_skipped_host"
            continue
        if robots_verdict(rules, url) == "disallowed":
            page["status"] = "page_skipped_robots"
            continue
        page["fetched_at"] = _now()
        try:
            raw = _request(fetch, url, {}, sleep)
        except ValueError as error:
            page.update(status="page_failed", reason=str(error))
            continue
        page["sha256"] = hashlib.sha256(raw).hexdigest()
        page["file"] = f"pages/{hashlib.sha256(url.encode()).hexdigest()[:16]}.{'json' if raw[:1] == b'{' else 'html'}"
        (out / page["file"]).write_bytes(raw)
        page.update(status="fetched", raw=raw)
        log(f"원문 {len(pages)}: {kind} {page['status']}")

    parsed = [_parse_entry(entry, pages[entry["official_url"]], event_rows) for entry in entries]
    downloads: dict[str, dict] = {}
    for result in parsed:
        _fetch_items(result["items"], downloads, rules, fetch, out, sleep, log)
    rows = [row for entry, result in zip(entries, parsed)
            for row in _entry_rows(entry, pages[entry["official_url"]], result, downloads, rules)]

    _write_jsonl(out / "manifest.jsonl", rows)
    _write_jsonl(out / "pages.jsonl", [{key: value for key, value in page.items() if key != "raw"}
                                       for page in pages.values()])
    summary = {"started_at": started, "finished_at": _now(), "notices": len(document["data"]["notices"]),
               "entries": len(entries), "pages": len(pages), "rows": len(rows),
               "attachment_urls": len(downloads), "status": dict(Counter(row["status"] for row in rows)),
               "settings": {"interval_seconds": INTERVAL, "retries": RETRIES, "max_bytes": MAX_BYTES,
                            "page_hosts": sorted(PAGE_HOSTS), "file_hosts": sorted(FILE_HOSTS),
                            "event_archive": str(event_archive),
                            "welfare_archive": str(welfare_archive) if welfare_archive else None}}
    (out / "collect.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


# --- 보완 수집(브라우저·링크 누르기·큰 파일) ---

def _plan(row: dict) -> tuple[str, int] | None:
    """HTTP 1차에서 받지 못한 항목을 받을 방법과 크기 한도. 받을 방법이 없으면 None."""
    url = row.get("source_url")
    if row.get("attachment_index") is None or (url and urlsplit(url).hostname not in FILE_HOSTS):
        return None
    status, method = row["status"], row.get("fetch_method")
    if status == "saved" and method in ("browser", "browser_click") and not row.get("final_url"):
        return method, row.get("size_limit") or MAX_BYTES  # 출처를 확인하지 않던 버전으로 받은 파일은 다시 받아 확인한다.
    if status == "skipped_image" and row.get("robots") != "disallowed":
        return "http", MAX_BYTES  # 본문 이미지를 받지 않던 이전 collect 기록. robots가 허용했으므로 HTTP로 받는다.
    if status == "skipped_robots" or (status == "failed" and method == "http" and (
            row.get("reason") in ("HTTP 401", "HTTP 403") or row.get("format_by_header") == "html")):
        return "browser", MAX_BYTES  # robots 차단, 또는 세션·스크립트가 필요한 것으로 보이는 응답
    if status == "no_url" and row.get("kind") == "attachment" and row.get("label") and row.get("page_status") == "fetched":
        return "browser_click", MAX_BYTES  # 주소를 만들 수 없는 스크립트 링크는 원문 페이지에서 누른다.
    if status == "too_large" and (row.get("size_limit") or MAX_BYTES) < LARGE_MAX_BYTES:
        return method or "http", LARGE_MAX_BYTES
    return None


def complete(out: Path, *, browser_factory, fetch=fetch_url, sleep=time.sleep, log=lambda message: None) -> dict:
    """collect 결과에서 받지 못한 첨부를 보완해 manifest를 고친다. 처음 결과는 manifest-http.jsonl로 남긴다.

    robots 차단·401·403·HTML 응답은 브라우저, 주소 없는 스크립트 링크는 원문 페이지에서 누르기, 8MiB 초과는
    같은 방법으로 50MiB까지 다시 받는다. 한 항목이 차례로 여러 단계를 거칠 수 있다(예: 브라우저 → 큰 파일).
    """
    manifest = out / "manifest.jsonl"
    backup = out / "manifest-http.jsonl"
    if not backup.exists():
        backup.write_bytes(manifest.read_bytes())
    rows = read_manifest(out)
    rules = {host: _saved_robots(out, host) for host in sorted(PAGE_HOSTS | FILE_HOSTS)}
    done: dict[tuple, dict] = {}
    stages: Counter = Counter()
    browser = None
    try:
        for row in rows:
            url = row.get("source_url")
            # robots 판정·받은 방법이 없는 이전 기록도 같은 기준으로 채운다.
            row["robots"] = robots_verdict(rules, url)
            if "fetch_method" not in row:
                row["fetch_method"] = "http" if row["status"] in ("saved", "too_large", "failed") else None
            row["personal_data_suspected"] = personal_data_suspected(row)
            for _ in range(3):  # 단계는 http → browser → 큰 파일처럼 한 방향으로만 넘어간다.
                plan = _plan(row)
                if plan is None:
                    break
                method, limit = plan
                key = (method, limit, (row["official_url"], row["label"]) if method == "browser_click" else url)
                if key not in done:
                    if method == "http":
                        done[key] = _download(fetch, url, out, sleep, limit)
                    else:
                        browser = browser or browser_factory(out / "browser-downloads")
                        call = ((lambda size: browser.click(row["official_url"], row["label"], size))
                                if method == "browser_click" else (lambda size: browser.download(url, size)))
                        done[key] = _browser_fetch(call, method, out, sleep, limit)
                    stages[f"{method}{'_large' if limit == LARGE_MAX_BYTES else ''}:{done[key]['status']}"] += 1
                    log(f"보완 {len(done)}: {method} {limit} {done[key]['status']} {done[key]['format_by_header']}")
                row.update(_outcome_fields(row.get("label"), done[key]))
    finally:
        if browser is not None:
            browser.quit()
        _write_jsonl(manifest, rows)  # 중간에 멈춰도 그때까지 받은 결과를 남긴다.
    return {"requested": len(done), "by_stage_status": dict(stages)}


# 내려받기로 시작되지 않고 화면에 보인 응답(이미지 등)은 같은 주소를 페이지 안에서 다시 읽어 바이트를 얻는다.
_PAGE_FETCH = """
const [limit, done] = arguments;
fetch(location.href, {credentials: "include"}).then(async (response) => {
  const declared = Number(response.headers.get("content-length") || 0);
  if (declared > limit) return done({status: response.status, url: response.url, too_large: declared});
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (bytes.length > limit) return done({status: response.status, url: response.url, too_large: bytes.length});
  let binary = "";
  for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
  done({status: response.status, url: response.url, type: response.headers.get("content-type"),
        disposition: response.headers.get("content-disposition"), body: btoa(binary)});
}).catch((error) => done({error: String(error)}));
"""
_FIND_LINKS = "return [...document.querySelectorAll('a')].filter(" \
              "(a) => a.textContent.split(/\\s+/).filter(Boolean).join(' ') === arguments[0]);"
# chrome://downloads 목록의 가장 최근 항목 주소. Chrome은 리디렉션을 거친 마지막 주소를 `url`로 보여 준다.
_LAST_DOWNLOAD = """
const manager = document.querySelector("downloads-manager");
const list = manager && manager.shadowRoot && manager.shadowRoot.querySelector("#downloadsList");
const item = list && list.items && list.items[0];
return item ? (typeof item.url === "string" ? item.url : item.url && item.url.url) : null;
"""
_BLANK_PAGES = ("about:blank", "data:,")


def browser_arguments(hosts: frozenset[str]) -> list[str]:
    """허용 호스트 밖 요청을 브라우저 전체에서 막는다. 이름은 host-rules로, IP·루프백은 닿지 않는 프록시로 보낸다."""
    allowed = sorted(hosts)
    return ["--headless=new",
            "--host-rules=MAP * ~NOTFOUND, " + ", ".join(f"EXCLUDE {host}" for host in allowed),
            "--proxy-server=http://127.0.0.1:1",
            "--proxy-bypass-list=" + ";".join([*allowed, "<-loopback>"])]


def _check_shown(url: str, hosts: frozenset[str], *, allow_blank: bool = False) -> None:
    """브라우저가 보여 주는 주소가 허용 호스트의 https인지 확인한다(리디렉션·스크립트 이동, file:·data: 포함)."""
    if allow_blank and url in _BLANK_PAGES:
        return
    parts = urlsplit(url or "")
    if parts.scheme != "https" or parts.hostname not in hosts:
        raise RejectedHost(f"브라우저가 허용 밖 주소로 이동했습니다({parts.scheme}://{parts.hostname}).")


class ChromeDownloader:
    """설치된 Chrome을 헤드리스로 띄운다. 드라이버는 Selenium Manager가 고른다(선택 의존성, README 참고).

    허용 호스트 밖 요청은 브라우저 설정으로 막고, 이동·내려받기가 끝날 때마다 실제 주소를 다시 확인한다.
    요청마다 새 하위 폴더를 내려받기 위치로 정해 앞선 실패·중단분이 섞이지 않게 한다. 한 번에 한 주소만 연다.
    """

    def __init__(self, directory: Path):
        from selenium import webdriver
        from selenium.common.exceptions import WebDriverException

        self.error = WebDriverException
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = directory
        self.count = 0
        options = webdriver.ChromeOptions()
        for argument in browser_arguments(PAGE_HOSTS | FILE_HOSTS):
            options.add_argument(argument)
        options.add_experimental_option("prefs", {
            "download.default_directory": str(directory), "download.prompt_for_download": False,
            "download.directory_upgrade": True, "plugins.always_open_pdf_externally": True})
        self.driver = webdriver.Chrome(options=options)
        self.driver.set_page_load_timeout(60)
        self.driver.set_script_timeout(120)

    def _target(self) -> Path:
        self.count += 1
        target = self.directory / str(self.count)
        target.mkdir(mode=0o700)
        self.driver.execute_cdp_cmd("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(target)})
        return target

    def _wait(self, target: Path, limit: int, start_seconds: float) -> dict | None:
        """내려받기가 끝나면 바이트를 읽고 지운다. start_seconds 안에 시작되지 않으면 None."""
        started = time.monotonic()
        while time.monotonic() - started < 600:
            try:
                files = [(path, path.stat().st_size) for path in target.iterdir()]
            except FileNotFoundError:  # Chrome이 .crdownload 이름을 바꾸는 순간
                time.sleep(0.2)
                continue
            if any(size > limit for _, size in files):
                raise ValueError("브라우저 내려받기가 허용 크기를 초과했습니다.")
            finished = [path for path, _ in files if not path.name.endswith(".crdownload")]
            if finished and len(finished) == len(files):
                raw = finished[0].read_bytes()
                finished[0].unlink()
                return {"raw": raw, "filename": finished[0].name}
            if not files and time.monotonic() - started > start_seconds:
                return None
            time.sleep(0.2)
        raise ValueError("브라우저 내려받기가 끝나지 않았습니다.")

    def _download_source(self) -> str:
        """방금 끝난 내려받기의 실제 출처 주소를 chrome://downloads에서 읽어 허용 호스트인지 확인한다."""
        page = self.driver.current_window_handle
        self.driver.switch_to.new_window("tab")
        try:
            self.driver.get("chrome://downloads/")
            source = self.driver.execute_script(_LAST_DOWNLOAD)
        finally:
            self.driver.close()
            self.driver.switch_to.window(page)
        if not isinstance(source, str):
            raise RejectedHost("내려받은 파일의 출처 주소를 확인할 수 없습니다.")
        _check_shown(source, FILE_HOSTS)
        return source

    def download(self, url: str, limit: int) -> dict:
        url = checked_url(url, FILE_HOSTS)
        try:
            target = self._target()
            self.driver.get(url)
            got = self._wait(target, limit, 3)
            if got is not None:
                _check_shown(self.driver.current_url, PAGE_HOSTS | FILE_HOSTS, allow_blank=True)
                return {**got, "final_url": self._download_source()}
            _check_shown(self.driver.current_url, FILE_HOSTS)
            shown = urlsplit(self.driver.current_url)
            if (shown.hostname, shown.path) != (urlsplit(url).hostname, urlsplit(url).path):
                raise RejectedHost("브라우저가 다른 주소로 이동했습니다.")
            got = self.driver.execute_async_script(_PAGE_FETCH, limit)
        except self.error as error:
            raise ValueError(f"브라우저 오류: {type(error).__name__}") from None
        if got.get("error"):
            raise ValueError(f"브라우저 요청 실패: {got['error']}")
        _check_shown(got.get("url"), FILE_HOSTS)
        if got.get("too_large"):
            raise ValueError("브라우저 응답이 허용 크기를 초과했습니다.")
        if got.get("status") != 200:
            raise ValueError(f"HTTP {got.get('status')}")
        return {"raw": base64.b64decode(got["body"]), "content_type": got.get("type"),
                "disposition": got.get("disposition"), "final_url": got["url"]}

    def click(self, page_url: str, label: str, limit: int) -> dict:
        """원문 페이지에서 표기 이름이 같은 링크 하나를 눌러 내려받는다. 같은 이름이 여럿이면 고르지 않는다."""
        page_url = checked_url(page_url, PAGE_HOSTS)
        try:
            target = self._target()
            self.driver.get(page_url)
            _check_shown(self.driver.current_url, PAGE_HOSTS)
            time.sleep(BROWSER_INTERVAL)  # 원문 페이지 요청과 첨부 요청 사이 간격
            links = self.driver.execute_script(_FIND_LINKS, label)
            if len(links) != 1:
                raise ValueError(f"원문 페이지에서 표기 이름이 같은 링크가 {len(links)}개입니다.")
            main = self.driver.current_window_handle
            self.driver.execute_script("arguments[0].click();", links[0])
            got = self._wait(target, limit, 15)
            opened = []
            for handle in self.driver.window_handles:  # 새 창으로 열린 내려받기 창의 주소도 확인하고 닫는다.
                if handle != main:
                    self.driver.switch_to.window(handle)
                    opened.append(self.driver.current_url)
                    self.driver.close()
            self.driver.switch_to.window(main)
            for shown in opened:
                _check_shown(shown, PAGE_HOSTS | FILE_HOSTS, allow_blank=True)
            _check_shown(self.driver.current_url, PAGE_HOSTS | FILE_HOSTS)
            if got is None:
                raise ValueError("링크를 눌러도 내려받기가 시작되지 않았습니다.")
            return {**got, "final_url": self._download_source()}
        except self.error as error:
            raise ValueError(f"브라우저 오류: {type(error).__name__}") from None

    def quit(self) -> None:
        self.driver.quit()
        shutil.rmtree(self.directory, ignore_errors=True)  # 이 단계가 만든 임시 내려받기 폴더만 지운다.


# --- 보고서 ---

def summarize(rows: list[dict], expected: list[str] = ()) -> dict:
    files = [row for row in rows if row["attachment_index"] is not None]
    saved = {row["sha256"]: row for row in files if row["status"] == "saved"}
    formats: dict[str, dict] = defaultdict(lambda: {"files": 0, "bytes": 0, "min": None, "max": None})
    for row in saved.values():
        entry = formats[row["format_by_header"]]
        entry["files"] += 1
        entry["bytes"] += row["bytes"]
        entry["min"] = row["bytes"] if entry["min"] is None else min(entry["min"], row["bytes"])
        entry["max"] = row["bytes"] if entry["max"] is None else max(entry["max"], row["bytes"])
    # 같은 첨부는 주소로, 주소가 없는 스크립트 링크는 (원문, 표기 이름)으로 한 번만 센다.
    items = {row["source_url"] or (row["official_url"], row["label"] or row["attachment_index"]): row for row in files}
    by_page = {row["official_url"]: row for row in rows}
    mismatches = {(row["source_url"], row["label"]): row for row in files if row["format_match"] is False}
    unresolved = [row for row in items.values() if row["status"] != "saved"]
    failures = {(row["official_url"], row.get("source_url")): row for row in rows
                if row["status"] in ("page_failed", "parse_failed")}
    failures.update({key: row for key, row in items.items() if row["status"] != "saved"})

    def stage(row: dict) -> str:
        return f"{row.get('fetch_method')}{'_large' if row.get('size_limit') == LARGE_MAX_BYTES else ''}"

    return {
        "notices": len({row["event_id"] for row in rows if row["event_id"]}),
        "document_versions": len({row["document_version_id"] for row in rows if row["document_version_id"]}),
        "official_urls": len(by_page),
        "rows_by_status": dict(Counter(row["status"] for row in rows)),
        "file_rows_by_kind": dict(Counter(row["kind"] for row in files)),
        "items": len(items),
        "items_by_kind_status": dict(Counter(f"{row['kind']}:{row['status']}" for row in items.values())),
        "saved_items_by_stage": dict(Counter(stage(row) for row in items.values() if row["status"] == "saved")),
        "unresolved_by_reason": dict(Counter(f"{row['kind']}:{row['status']}:{stage(row)}:{row.get('reason')}"
                                             for row in unresolved)),
        "items_by_robots": dict(Counter(str(row.get("robots")) for row in items.values())),
        "saved_files": len(saved),
        "saved_files_by_kind": dict(Counter(row["kind"] for row in saved.values())),
        "saved_bytes": sum(row["bytes"] for row in saved.values()),
        "personal_data_suspected_rows": sum(1 for row in rows if row.get("personal_data_suspected")),
        "personal_data_suspected_files": len({row["sha256"] for row in files
                                              if row.get("personal_data_suspected") and row["status"] == "saved"}),
        "formats": dict(sorted(formats.items(), key=lambda item: -item[1]["files"])),
        "extension_formats": dict(Counter(str(row["format_by_extension"]) for row in items.values())),
        "pages_by_board": dict(Counter(row["board"] for row in by_page.values())),
        "parsers": dict(Counter(str(row["parser"]) for row in by_page.values())),
        "parser_rejections": sorted({(row["board"], row["parser_error"]) for row in rows if row["parser_error"]}),
        "mismatches": [{key: row[key] for key in ("official_url", "kind", "label", "server_filename",
                                                     "format_by_extension", "format_by_header", "file")}
                       for row in mismatches.values()],
        "failures": [{key: row.get(key) for key in ("official_url", "board", "kind", "label", "source_url", "status",
                                                    "fetch_method", "size_limit", "bytes", "reason")}
                     for row in failures.values()],
        "expected": {digest: sorted({row["file"] for row in files if row["sha256"] == digest}) for digest in expected},
    }


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True, parser_class=CollectionArguments)
    run = commands.add_parser("collect", help="공개 공지의 원문 첨부를 HTTP로 내려받아 manifest.jsonl을 쓴다.")
    run.add_argument("--out", required=True, type=Path, help="Git 제외 개인 자료 폴더(data/private/…)")
    run.add_argument("--event-archive", required=True, type=Path,
                     help="행사 API 보관 묶음 폴더(page-N.json). 공개 API 원문 주소는 apiKey 없이 응답하지 않는다.")
    run.add_argument("--welfare-archive", type=Path,
                     help="복지 API 보관 묶음 폴더(detail-WLF….xml). 복지로 상세 화면은 스크립트로 그려진다.")
    run.add_argument("--extra-url", action="append", default=[], help="공개본 밖에서 함께 받을 원문 주소(반복 가능)")
    supplement = commands.add_parser("complete", help="받지 못한 첨부를 브라우저·링크 누르기·50MiB 한도로 보완한다.")
    supplement.add_argument("--out", required=True, type=Path)
    summary = commands.add_parser("report", help="manifest.jsonl에서 형식별 요약을 만든다.")
    summary.add_argument("--out", required=True, type=Path)
    summary.add_argument("--expect", action="append", default=[], help="대조할 SHA-256(반복 가능)")
    args = parser.parse_args()
    log = lambda message: print(message, file=sys.stderr, flush=True)  # noqa: E731
    try:
        if args.action == "collect":
            document_raw = _request(fetch_url, API_URL, {}, lambda _: None)
            result = collect(args.out, document_raw, event_archive=args.event_archive,
                             welfare_archive=args.welfare_archive, extra_urls=args.extra_url,
                             log=log)
        elif args.action == "complete":
            result = complete(args.out, browser_factory=ChromeDownloader, log=log)
        else:
            result = summarize(read_manifest(args.out), args.expect)
            (args.out / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")
    except (ValueError, OSError, ImportError) as error:
        print(f"첨부 수집 실패: {error}", file=sys.stderr)
        return 1
    print(json.dumps({key: value for key, value in result.items() if not isinstance(value, list)},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
