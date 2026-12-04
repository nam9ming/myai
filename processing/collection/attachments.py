"""운영 시민 공지가 가리키는 원문 게시글의 첨부를 모두 내려받아 보관하고 공지·원문·첨부 연결 목록과 형식 보고서를 만든다.

collect: 공개 API의 공지·원문 목록을 받아 원문 페이지마다 기존 파서(없거나 거부하면 범용 링크 추출)로 첨부를 뽑고,
허용 호스트의 첨부·본문 이미지를 순차로 내려받아 SHA-256 이름으로 한 번만 저장한다. 부모 HTML도 함께 보관한다.
complete: robots가 막았거나 HTTP로 받지 못한(401·403·HTML 화면) 첨부는 헤드리스 Chrome(Selenium)으로,
주소를 만들 수 없는 스크립트 링크는 원문 페이지에서 눌러 주소를 얻어, 8MiB를 넘은 첨부는 50MiB 한도로 다시 받는다.
report: manifest.jsonl을 읽어 형식별 건수·크기·불일치·실패와 기대 해시 대조 결과를 쓴다.
내려받은 파일은 형식 판정만 하고 열거나 실행하지 않는다(압축·OLE는 목차와 형식 표식만 읽는다).
모든 출력은 승인된 data/private 루트 바로 아래 폴더에만 쓴다.
"""

import base64
import codecs
from collections import Counter, defaultdict
from datetime import UTC, datetime
import hashlib
from html.parser import HTMLParser
from http.client import HTTPSConnection
from io import BytesIO
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys
import time
from urllib.parse import parse_qs, quote, unquote, unquote_plus, urljoin, urlsplit, urlunsplit
from zipfile import ZIP_STORED, ZipFile

from . import robots
from .__main__ import decode_input
from .capture import CAPTURE_ROOT, private_stat
from .cli import CollectionArguments
from .edu_courses import parse_course_detail
from .gosi_notices import _DOWNLOAD_URL as GOSI_DOWNLOAD_URL, _URI_SAFE, _download_url, parse_gosi_attachments
from .libraries import parse_board_media, parse_library_media
from .media import HWPX_MIME, SIGNATURES
from .official_web import BOARDS, DETAIL_MAX_BYTES, OFFICIAL_ORIGIN, SourceHTTPError, _fetch
from .welfare_api import parse_detail as parse_welfare_detail

API_URL = "https://noctide.dev/api/v1/citizen/notices"
PRIVATE_ROOT = CAPTURE_ROOT.parent  # 이 저장소의 data/private
PAGE_HOSTS = frozenset({"www.anseong.go.kr", "reservation.anseong.go.kr"})
# 복지로 상세 화면은 스크립트로 그려지므로 보관한 복지 API 상세의 서식·자료 주소를 첨부로 받는다(2026-12-05 지시).
WELFARE_HOST = "www.bokjiro.go.kr"
FILE_HOSTS = frozenset({"www.anseong.go.kr", "eminwon.anseong.go.kr", WELFARE_HOST})
INTERVAL = 0.8  # 요청 사이 최소 간격(초). robots.txt의 Crawl-delay가 더 길면 그 값을 쓴다. 요청은 하나씩 보낸다.
BROWSER_INTERVAL = 1.5  # 브라우저 요청 사이 최소 간격(초). 브라우저도 한 번에 하나만 요청한다.
RETRIES = 2
MAX_ATTEMPTS = 3  # 일시 실패(연결·브라우저 오류)를 보완 단계에서 다시 시도하는 전체 횟수
MAX_BYTES = DETAIL_MAX_BYTES  # 기존 매체 보관 한도(파일당 8MiB)를 따른다.
ZIP_ENTRY_LIMIT = 500  # manifest에 남길 ZIP 항목 이름 수 한도
LARGE_MAX_BYTES = 50 * 1024 * 1024  # 8MiB를 넘은 첨부만 보완 단계에서 이 한도로 다시 받는다(2026-12-05 지시).
FETCH_VERSION = 2  # 브라우저 받기 방식. 1은 화면 이동·내려받기 관리자를 쓰던 이전 방식이다.
SAVED = ("saved", "saved_unverified")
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
# OLE 복합 문서는 HWP5·DOC·XLS·PPT가 같은 서명을 쓴다. 본문이 아니라 디렉터리의 스트림 이름으로만 가른다.
_OLE_STREAMS = (("hwp", ("FileHeader",)), ("doc", ("WordDocument",)), ("xls", ("Workbook", "Book")),
                ("ppt", ("PowerPoint Document",)))
_OLE_END = 0xFFFFFFFA  # 이 값 이상은 끝·빈 섹터 표시다.
_OLE_DIRECTORY_LIMIT = 256
_OOXML = (("word/", "docx"), ("xl/", "xlsx"), ("ppt/", "pptx"))
# 첨부 대신 온 오류 응답으로 보는 형식과, 저장하되 형식을 확정하지 못한 것으로 남기는 형식
FAILED_FORMATS = frozenset({"html", "json", "empty"})
UNVERIFIED_FORMATS = frozenset({"text", "xml", "unknown", "ole", "zip_broken"})
_EXTENSION_ALIASES = {"jpg": "jpeg", "jpe": "jpeg", "tif": "tiff"}
_SIZE_SUFFIX = re.compile(r"\s*\[[^\]]*\]\s*$")


def _zip_format(raw: bytes) -> str:
    """중앙 디렉터리만 읽는다. 압축된 항목은 풀지 않으므로 mimetype이 압축돼 있으면 세부 형식을 정하지 않는다."""
    try:
        with ZipFile(BytesIO(raw)) as package:
            infos = {info.filename: info for info in package.infolist()}
            entry = infos.get("mimetype")
            # HWPX·ODF 규격은 mimetype을 압축 없이 둔다. 저장(STORED) 항목을 읽는 것은 압축 해제가 아니다.
            if entry is not None and entry.compress_type == ZIP_STORED and entry.compress_size == entry.file_size <= 256:
                with package.open(entry) as stream:
                    mime = stream.read(257).strip()
                if mime == HWPX_MIME:
                    return "hwpx"
                if mime.startswith(b"application/vnd.oasis.opendocument."):
                    return "odf"
            if "[Content_Types].xml" in infos:
                return next((fmt for prefix, fmt in _OOXML if any(name.startswith(prefix) for name in infos)), "ooxml")
            return "zip"
    except Exception:  # 손상·변조된 압축(LZMAError·BadZipFile 등)은 형식을 정하지 않는다.
        return "zip_broken"


def _ole_names(raw: bytes) -> set[str] | None:
    """OLE 머리·FAT·디렉터리 섹터만 읽어 스트림 이름을 모은다. 구조가 맞지 않으면 None."""
    if len(raw) < 512 or raw[28:30] != b"\xfe\xff":
        return None
    size = 1 << int.from_bytes(raw[30:32], "little")
    if size not in (512, 4096):
        return None

    def sector(number: int) -> bytes | None:
        start = (number + 1) * size
        return raw[start:start + size] if number < _OLE_END and start + size <= len(raw) else None

    fat: list[int] = []
    for index in range(109):  # 머리의 DIFAT 칸(첫 109개 FAT 섹터)만 쓴다.
        block = sector(int.from_bytes(raw[76 + 4 * index:80 + 4 * index], "little"))
        if block is None:
            break
        fat.extend(int.from_bytes(block[offset:offset + 4], "little") for offset in range(0, size, 4))
    names: set[str] = set()
    number, seen = int.from_bytes(raw[48:52], "little"), set()
    while number < _OLE_END and number not in seen and len(seen) < _OLE_DIRECTORY_LIMIT:
        seen.add(number)
        block = sector(number)
        if block is None:
            return None
        for offset in range(0, size, 128):
            length = int.from_bytes(block[offset + 64:offset + 66], "little")
            if 2 <= length <= 64 and length % 2 == 0:
                names.add(block[offset:offset + length - 2].decode("utf-16-le", "replace"))
        number = fat[number] if number < len(fat) else _OLE_END
    return names


def _ole_format(raw: bytes) -> str:
    names = _ole_names(raw) or set()
    found = [fmt for fmt, marks in _OLE_STREAMS if any(mark in names for mark in marks)]
    return found[0] if len(found) == 1 else "ole"


def detect_format(raw: bytes) -> str:
    """파일 머리(매직 바이트)와 컨테이너 목차(ZIP 중앙 디렉터리·OLE 디렉터리)로 형식을 정한다."""
    if not raw:
        return "empty"
    if raw.startswith(SIGNATURES["pdf"]):
        return "pdf"
    if raw.startswith(SIGNATURES["hwp"]):
        return _ole_format(raw)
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
    if head.startswith(b"<"):  # `<html` 표식 없는 HTML 조각·스크립트 오류 응답
        return "html"
    if head.startswith((b"{", b"[")):
        return "json"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(raw[:1024])  # 끝에서 잘린 글자는 허용한다.
    except UnicodeDecodeError:
        return "unknown"
    return "text" if b"\x00" not in raw[:1024] else "unknown"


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


def zip_entries(raw: bytes) -> list[str] | None:
    """중앙 디렉터리의 항목 이름만 읽는다(풀지 않음). UTF-8 표시가 없는 이름은 cp437로 읽힌 CP949로 보고 되돌린다."""
    try:
        with ZipFile(BytesIO(raw)) as package:
            infos = package.infolist()
    except Exception:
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


def _event_api(raw: bytes, title: str | None, all_rows: list[dict]) -> tuple[list[dict], str | None]:
    """행사 API 목록에서 원문 제목과 같은 행의 첨부를 찾는다. (첨부 후보, 어디서 찾았는지 메모).

    그 쪽에서 찾았어도 보관 전체에 같은 제목이면서 첨부가 다른 행이 있으면 고르지 않는다. 같은 제목의 반복 행사(야시장 등)는
    첨부가 모두 같을 때만 받는다.
    """
    rows = json.loads(raw).get("list")
    if not isinstance(rows, list):
        raise ValueError("행사 API 목록 형식이 아닙니다.")

    def attachments(pool: list) -> set:
        return {(row.get("ATTACH_ID"), row.get("THUMBNAIL")) for row in pool
                if isinstance(row, dict) and _same(row.get("TITLE"), title)}

    on_page, everywhere = attachments(rows), attachments(all_rows)
    if len(on_page | everywhere) != 1:
        raise ValueError(f"행사 API에서 제목이 같은 행사의 첨부를 하나로 정할 수 없습니다({len(on_page | everywhere)}가지).")
    note = None if on_page else "원문 쪽에 같은 제목이 없어 보관한 전체 쪽에서 제목으로 찾았습니다."
    attach, thumbnail = next(iter(on_page | everywhere))
    if not attach:
        return [], note
    prefix = f"{OFFICIAL_ORIGIN}/api/v1/event/image/view.do?attachId="
    url = thumbnail if isinstance(thumbnail, str) and thumbnail.startswith(prefix) else None
    return [{"kind": "attachment", "source_url": url, "label": None}], note


def page_media(url: str, raw: bytes, *, title: str | None = None,
               event_rows: list[dict] = ()) -> tuple[str, list[dict], str | None]:
    """(사용한 파서, 첨부 후보, 기존 파서 거부 사유·찾은 경로 메모). 기존 파서가 거부하면 범용 추출로 대신하고 사유를 남긴다."""
    kind = page_kind(url)
    if kind == "event-api":
        return (kind, *_event_api(raw, title, list(event_rows)))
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



# --- 주소·연결 안전 ---

class RejectedURL(ValueError):
    """Python과 브라우저의 해석이 갈릴 수 있는 표기이거나 허용 밖 호스트인 주소."""


class RejectedHost(ValueError):
    """연결 목적지가 공인 IP가 아니거나, 브라우저 응답의 주소가 요청과 다름."""


class BrowserError(ValueError):
    """브라우저·드라이버의 일시 오류. 보완 단계에서 횟수 한도 안에 다시 시도한다."""


# 역슬래시·제어 문자·공백·ASCII 밖 글자는 브라우저가 Python과 다르게 풀 수 있어 받지 않는다(예: `https://a\@b/`).
_UNSAFE_URL = re.compile(r"[^\x21-\x7e]|\\")


def checked_url(url: object, hosts: frozenset[str]) -> str:
    """허용 호스트의 https 기본 포트 주소만 받아 검사한 scheme·host·path·query로 다시 조립한다(userinfo·포트·조각 없음)."""
    if not isinstance(url, str) or _UNSAFE_URL.search(url):
        raise RejectedURL("주소에 역슬래시·공백·제어 문자 등 해석이 갈릴 수 있는 글자가 있습니다.")
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
    except ValueError:
        raise RejectedURL("주소 형식을 해석할 수 없습니다.") from None
    if parts.scheme != "https" or "@" in parts.netloc or parts.netloc != hostname:
        raise RejectedURL("https가 아니거나 사용자 정보·포트가 든 주소입니다.")
    if hostname not in hosts:
        raise RejectedURL(f"허용하지 않는 호스트입니다({hostname}).")
    return urlunsplit(("https", hostname, parts.path or "/", parts.query, ""))


def public_address(host: str) -> str:
    """이름 해석 결과가 모두 공인 IP일 때 첫 주소를 돌려준다. 사설·루프백·링크로컬 등이 하나라도 섞이면 거부한다."""
    addresses = list(dict.fromkeys(info[4][0] for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)))
    if not addresses or not all(ipaddress.ip_address(address.split("%")[0]).is_global for address in addresses):
        raise RejectedHost(f"{host}의 주소가 공인 IP가 아닙니다.")
    return addresses[0]


class PinnedHTTPSConnection(HTTPSConnection):
    """확인한 공인 IP의 443 포트로만 연결한다. 인증서 확인과 SNI는 원래 호스트 이름으로 한다."""

    def connect(self):
        if self.port != 443:
            raise RejectedHost("443 밖의 포트로 연결하지 않습니다.")
        self.sock = socket.create_connection((public_address(self.host), self.port), self.timeout,
                                            self.source_address)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


def fetch_url(url: str, received: dict, limit: int) -> bytes:
    parts = urlsplit(checked_url(url, PAGE_HOSTS | FILE_HOSTS | {urlsplit(API_URL).hostname}))
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return _fetch("GET", path, None, limit, host=parts.hostname, source=parts.hostname, received=received,
                  max_bytes=LARGE_MAX_BYTES, connection_class=PinnedHTTPSConnection)


def _transient(error: ValueError) -> bool:
    return ((isinstance(error, SourceHTTPError) and error.status >= 500)
            or str(error).endswith(robots._FETCH_ERRORS))


def _request(fetch, url: str, received: dict, sleep, limit: int = MAX_BYTES, interval: float = INTERVAL) -> bytes:
    """연결 실패·시간 초과·HTTP 5xx만 최대 2회 다시 요청한다."""
    for attempt in range(RETRIES + 1):
        sleep(interval if attempt == 0 else interval * 3)
        received.clear()
        try:
            return fetch(url, received, limit)
        except ValueError as error:
            if not _transient(error) or attempt == RETRIES:
                raise
    raise AssertionError("unreachable")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# --- 출력 폴더 ---

class OutputDir:
    """승인된 data/private 루트 바로 아래 출력 폴더. 하위 폴더·파일은 디렉터리 fd와 O_NOFOLLOW로만 연다.

    쓰기는 임시 파일에 끝까지 쓴 뒤 바꿔 넣으므로 읽는 쪽에는 반쯤 쓴 파일이 보이지 않는다.
    """

    SUBDIRS = ("files", "pages", "robots")
    _DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def __init__(self, out: Path, private_root: Path = PRIVATE_ROOT):
        root, out = Path(os.path.abspath(private_root)), Path(os.path.abspath(out))
        if (root.parts[-2:] != ("data", "private") or out.parent != root
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", out.name) is None):
            raise ValueError("출력 폴더는 승인된 data/private 루트 바로 아래의 이름이어야 합니다.")
        self.fds: dict[str | None, int] = {}
        try:
            root_fd = os.open(root, self._DIRECTORY)
        except OSError:
            raise ValueError("data/private 루트를 열 수 없습니다(심볼릭 링크 불가).") from None
        try:
            if root.resolve() != root:
                raise ValueError("data/private 루트 경로에 심볼릭 링크를 쓸 수 없습니다.")
            private_stat(root_fd)
            self.fds[None] = self._directory(root_fd, out.name)
            for name in self.SUBDIRS:
                self.fds[name] = self._directory(self.fds[None], name)
        except BaseException:
            self.close()
            raise
        finally:
            os.close(root_fd)

    def _directory(self, parent: int, name: str) -> int:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent)
        except FileExistsError:
            pass
        try:
            descriptor = os.open(name, self._DIRECTORY, dir_fd=parent)
        except OSError:
            raise ValueError(f"출력 하위 폴더 {name}을 안전하게 열 수 없습니다(심볼릭 링크 불가).") from None
        private_stat(descriptor)
        return descriptor

    def close(self) -> None:
        for descriptor in self.fds.values():
            os.close(descriptor)
        self.fds = {}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @staticmethod
    def _name(name: str) -> str:
        if name in ("", ".", "..") or "/" in name or "\x00" in name:
            raise ValueError("출력 파일 이름이 올바르지 않습니다.")
        return name

    def read(self, sub: str | None, name: str, limit: int) -> bytes | None:
        try:
            descriptor = os.open(self._name(name), os.O_RDONLY | os.O_NOFOLLOW, dir_fd=self.fds[sub])
        except FileNotFoundError:
            return None
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError(f"{name}은 일반 파일이어야 합니다.")
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise ValueError(f"{name}이 허용 크기를 초과했습니다.")
        return raw

    def write(self, sub: str | None, name: str, data: bytes) -> None:
        directory, name = self.fds[sub], self._name(name)
        temporary = f".{name}.{os.getpid()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
            raise

    def store(self, name: str, data: bytes) -> None:
        """해시 이름 파일은 같은 내용일 때만 그대로 둔다. 중단된 쓰기로 내용이 다르면 바로잡는다(지우거나 이름을 바꾸지 않음)."""
        if self.read("files", name, len(data)) != data:
            self.write("files", name, data)


def _write_jsonl(out: OutputDir, name: str, rows: list[dict]) -> None:
    out.write(None, name, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8"))


def _read_jsonl(out: OutputDir, name: str) -> list[dict]:
    raw = out.read(None, name, 1024 * 1024 * 1024)
    # splitlines()는 U+2028 같은 유니코드 줄 구분자에서도 끊으므로 \n으로만 나눈다.
    return [json.loads(line) for line in (raw or b"").decode("utf-8").split("\n") if line]


def read_manifest(out: OutputDir) -> list[dict]:
    return _read_jsonl(out, "manifest.jsonl")


def _group(row: dict) -> tuple:
    return row.get("event_id"), row.get("document_version_id"), row["official_url"]


def _row_key(row: dict) -> tuple:
    if row.get("attachment_index") is None:
        return (*_group(row), None)
    return (*_group(row), row.get("source_url") or row.get("label") or row["attachment_index"])


def merge_rows(old: list[dict], new: list[dict]) -> list[dict]:
    """새 결과로 같은 공지·원문의 줄을 바꾸되, 이번에 다루지 않은 공지·원문의 기존 줄은 그대로 남긴다.

    전에 저장한 첨부를 이번에 받지 못하면(일시 오류 등) 기존 저장 줄을 남긴다.
    """
    saved = {_row_key(row): row for row in old if row["status"] in SAVED}
    groups = {_group(row) for row in new}
    merged = [saved.get(_row_key(row), row) if row["status"] not in SAVED else row for row in new]
    return merged + [row for row in old if _group(row) not in groups]


def write_manifest(out: OutputDir, rows: list[dict]) -> None:
    """바꾸기 전 manifest를 manifest.prev.jsonl로 남기고 새 manifest를 바꿔 넣는다."""
    previous = out.read(None, "manifest.jsonl", 1024 * 1024 * 1024)
    if previous is not None:
        out.write(None, "manifest.prev.jsonl", previous)
    _write_jsonl(out, "manifest.jsonl", rows)


# --- robots·개인정보 표시 ---

def _robots(fetch, host: str, out: OutputDir, sleep) -> dict | None:
    """robots.py와 같은 기준이다. 원문을 받지 못하면(HTTP 200 밖·연결 실패·시간 초과) None으로 규칙 없이 진행하고
    (2026-11-29 사용자 결정), HTTP 200인데 읽거나 해석하지 못하면 멈춘다."""
    try:
        raw = _request(fetch, f"https://{host}/robots.txt", {}, sleep, robots.MAX_BYTES)
    except SourceHTTPError:
        return None
    except ValueError as error:
        if str(error).endswith(robots._FETCH_ERRORS):
            return None
        raise ValueError(f"{host} robots.txt를 확인할 수 없어 멈춥니다: {error}") from None
    out.write("robots", f"{host}.txt", raw)
    return robots.robots_rules(raw) if robots.robots_text(raw) else None


def _saved_robots(out: OutputDir, host: str) -> dict | None:
    raw = out.read("robots", f"{host}.txt", robots.MAX_BYTES)
    return None if raw is None or not robots.robots_text(raw) else robots.robots_rules(raw)


def robots_verdict(rules: dict[str, dict | None], url: str | None) -> str | None:
    """allowed·disallowed, robots.txt 원문을 받지 못한 호스트는 unavailable. 확인하지 않은 호스트는 None."""
    try:
        host = urlsplit(url).hostname if url else None
    except ValueError:
        return None
    if host not in rules:
        return None
    if rules[host] is None:
        return "unavailable"
    return "allowed" if robots.allowed(rules[host], url) else "disallowed"


def host_interval(rules: dict[str, dict | None], url: str | None, base: float) -> float:
    """robots.txt의 Crawl-delay가 기본 간격보다 길면 그 값을 쓴다."""
    try:
        host_rules = rules.get(urlsplit(url).hostname) if url else None
    except ValueError:
        host_rules = None
    return max(base, float((host_rules or {}).get("delay") or 0.0))


# 파일 이름·게시판 표기·원문 제목·ZIP 항목 이름의 낱말만 본다(공백 무시). 내용은 열지 않는다.
_PERSONAL = re.compile(r"공시송달|송달|명단|명부|개인정보|주민등록|체납|압류|합격자|당첨자|수급자|과태료")
# 제목에는 흔해 파일 이름에서만 보는 낱말
_PERSONAL_FILE = re.compile(r"대상자|선정결과|선발결과|반송|처분")


def personal_data_suspected(row: dict) -> bool:
    """고시·공고 첨부는 공시송달 명단 같은 개인정보가 흔해(README) 기본으로 의심한다."""
    if row.get("board") == "gosi" and row.get("attachment_index") is not None:
        return True
    files = [row.get("label"), row.get("server_filename"), *(row.get("zip_entries") or [])]
    titles = [row.get("source_title"), row.get("notice_title")]
    compact = lambda text: re.sub(r"\s+", "", text) if isinstance(text, str) else ""  # noqa: E731
    return (any(_PERSONAL.search(compact(text)) for text in files + titles)
            or any(_PERSONAL_FILE.search(compact(text)) for text in files))


# --- 내려받기 ---

def _result(method: str, limit: int) -> dict:
    return {"fetch_method": method, "size_limit": limit, "collected_at": _now(), "status": "failed", "reason": None,
            "retryable": False, "file": None, "bytes": None, "sha256": None, "server_filename": None,
            "content_type": None, "format_by_header": None, "final_url": None, "zip_entries": None}


def _judge(raw: bytes, result: dict) -> tuple[str, str]:
    """형식과 상태를 정한다. 오류 응답 형식은 failed, 확정하지 못한 형식은 saved_unverified다."""
    fmt = detect_format(raw)
    result.update(sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), format_by_header=fmt,
                  zip_entries=zip_entries(raw) if fmt == "zip" else None)
    if fmt in FAILED_FORMATS:
        return fmt, "failed"
    return fmt, "saved_unverified" if fmt in UNVERIFIED_FORMATS else "saved"


def _store(out: OutputDir, raw: bytes, result: dict) -> dict:
    fmt, status = _judge(raw, result)
    if status == "failed":
        result["reason"] = {"html": "첨부 대신 HTML 화면을 받았습니다.", "json": "첨부 대신 JSON 응답을 받았습니다.",
                            "empty": "빈 응답입니다."}[fmt]
        return result
    relative = f"{result['sha256']}.{fmt}"
    out.store(relative, raw)  # 같은 SHA-256은 한 번만 저장한다.
    result.update(status=status, file=f"files/{relative}")
    return result


def _download(fetch, url: str, out: OutputDir, sleep, limit: int = MAX_BYTES, interval: float = INTERVAL) -> dict:
    received: dict = {}
    result = _result("http", limit)
    try:
        raw = _request(fetch, url, received, sleep, limit, interval)
    except SourceHTTPError as error:
        result.update(reason=f"HTTP {error.status}", retryable=error.status >= 500)
        return result
    except ValueError as error:
        if isinstance(error, (RejectedURL, RejectedHost)):
            result["status"] = "rejected_url" if isinstance(error, RejectedURL) else "rejected_host"
        elif str(error).endswith("허용 크기를 초과했습니다."):
            result["status"] = "too_large"
            result["bytes"] = int(received["content-length"]) if received.get("content-length", "").isdigit() else None
        result.update(reason=str(error), retryable=_transient(error))
        return result
    finally:
        result["server_filename"] = disposition_name(received.get("content-disposition"))
        result["content_type"] = received.get("content-type")
    result["final_url"] = checked_url(url, FILE_HOSTS)  # 리디렉션을 따르지 않으므로 요청 주소가 최종 주소다.
    return _store(out, raw, result)


def _browser_fetch(call, method: str, out: OutputDir, sleep, limit: int, expected: str | None,
                   interval: float = BROWSER_INTERVAL) -> dict:
    """브라우저로 받은 파일도 간격·한도·해시·형식 판정을 HTTP와 같게 한다. 응답 주소가 요청 주소와 다르면 저장하지 않는다."""
    result = _result(method, limit)
    sleep(interval)
    try:
        got = call(limit)
    except ValueError as error:
        if isinstance(error, (RejectedHost, RejectedURL)):
            result["status"] = "rejected_host" if isinstance(error, RejectedHost) else "rejected_url"
        elif str(error).endswith("허용 크기를 초과했습니다."):
            result["status"] = "too_large"
        result.update(reason=str(error), retryable=isinstance(error, BrowserError) or _transient(error))
        return result
    except OSError as error:
        result.update(reason=f"{type(error).__name__}: {error}", retryable=True)
        return result
    final = got.get("final_url")
    try:
        verified = checked_url(final, FILE_HOSTS)
    except RejectedURL:
        verified = None
    if verified is None or verified != final or (expected is not None and final != expected):
        result.update(status="rejected_host", reason="응답 주소가 요청 주소와 다르거나 허용 밖입니다.")
        return result
    result.update(final_url=final, fetch_version=FETCH_VERSION,
                  server_filename=disposition_name(got.get("disposition")) or got.get("filename"),
                  content_type=got.get("content_type"))
    return _store(out, got["raw"], result)


def _outcome_fields(label: str | None, outcome: dict) -> dict:
    server_name = outcome.get("server_filename")
    by_name = name_format(label) or name_format(server_name)
    by_header = outcome.get("format_by_header")
    fields = {key: outcome.get(key) for key in (
        "status", "reason", "retryable", "fetch_method", "size_limit", "file", "bytes", "sha256", "content_type",
        "final_url", "zip_entries", "collected_at")}
    fields.update(server_filename=server_name, format_by_extension=by_name, format_by_header=by_header,
                  format_match=None if by_name is None or by_header is None else by_name == by_header)
    if "fetch_version" in outcome:
        fields["fetch_version"] = outcome["fetch_version"]
    return fields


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


def _archived_page(url: str, kind: str, path: Path | None) -> dict:
    page = {"official_url": url, "board": kind, "status": "archived" if path else "page_failed",
            "reason": None if path else "보관 원본이 없습니다.", "file": str(path) if path else None, "sha256": None,
            "fetched_at": None}
    if path:
        page["raw"] = path.read_bytes()
        page["sha256"] = hashlib.sha256(page["raw"]).hexdigest()
    return page


def _page(url: str, out: OutputDir, rules: dict, fetch, sleep, archives: tuple, log) -> dict:
    kind = page_kind(url)
    if kind in ("event-api", WELFARE_HOST):
        return _archived_page(url, kind, _archive_path(kind, url, *archives))
    page = {"official_url": url, "board": kind, "status": None, "reason": None, "file": None, "sha256": None,
            "fetched_at": None}
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return {**page, "status": "page_failed", "reason": "원문 주소를 해석할 수 없습니다."}
    if host not in PAGE_HOSTS:
        return {**page, "status": "page_skipped_host"}
    if robots_verdict(rules, url) == "disallowed":
        return {**page, "status": "page_skipped_robots"}
    page["fetched_at"] = _now()
    try:
        raw = _request(fetch, url, {}, sleep, MAX_BYTES, host_interval(rules, url, INTERVAL))
    except ValueError as error:
        return {**page, "status": "page_failed", "reason": str(error)}
    page["sha256"] = hashlib.sha256(raw).hexdigest()
    page["file"] = f"pages/{hashlib.sha256(url.encode()).hexdigest()[:16]}.{'json' if raw[:1] == b'{' else 'html'}"
    out.write("pages", page["file"].removeprefix("pages/"), raw)
    log(f"원문: {kind} fetched")
    return {**page, "status": "fetched", "raw": raw}


def _parse_entry(entry: dict, page: dict, event_rows: list[dict]) -> dict:
    result = {"parser": None, "parser_error": None, "items": [], "error": None}
    if "raw" in page:
        try:
            result["parser"], result["items"], result["parser_error"] = page_media(
                entry["official_url"], page["raw"], title=entry["source_title"], event_rows=event_rows)
        except Exception as error:  # 한 원문의 해석 실패가 나머지 수집을 멈추지 않게 사유만 남긴다.
            result["error"] = f"{type(error).__name__}: {error}"
    return result


def _fetch_items(items: list[dict], downloads: dict[str, dict], rules: dict, fetch, out: OutputDir, sleep,
                 log) -> None:
    """본문 이미지도 같은 규칙으로 받는다. robots가 막은 주소는 `complete` 단계로 넘긴다."""
    for item in items:
        url = item["source_url"]
        if url is None or url in downloads:
            continue
        try:
            if urlsplit(url).hostname not in FILE_HOSTS:
                downloads[url] = {"status": "skipped_host"}
                continue
            checked_url(url, FILE_HOSTS)
            if robots_verdict(rules, url) == "disallowed":
                downloads[url] = {"status": "skipped_robots"}
                continue
            downloads[url] = _download(fetch, url, out, sleep, MAX_BYTES, host_interval(rules, url, INTERVAL))
        except RejectedURL as error:
            downloads[url] = {"status": "rejected_url", "reason": str(error)}
        except Exception as error:  # 항목 하나의 오류(주소 해석·저장 등)가 나머지 수집을 멈추지 않게 한다.
            downloads[url] = {"status": "failed", "reason": f"{type(error).__name__}: {error}", "retryable": True}
        log(f"첨부 {len(downloads)}: {downloads[url]['status']} {downloads[url].get('format_by_header')}")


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


def collect(out: OutputDir, document_raw: bytes, *, event_archive: Path, welfare_archive: Path | None = None,
            extra_urls: list[str] = (), fetch=fetch_url, sleep=time.sleep, log=lambda message: None) -> dict:
    """원문마다 받고 해석하고 첨부를 받아 줄을 만든다. 중간에 멈춰도 그때까지의 줄을 기존 manifest와 합쳐 남긴다."""
    document = json.loads(document_raw)
    out.write(None, "notices.json", document_raw)
    started = _now()
    entries = _sources(document, list(extra_urls))
    rules = {host: _robots(fetch, host, out, sleep) for host in sorted(PAGE_HOSTS | FILE_HOSTS)}
    event_pages, event_rows = _event_archive(event_archive)
    archives = (event_pages, welfare_archive)
    pages: dict[str, dict] = {}
    downloads: dict[str, dict] = {}
    rows: list[dict] = []
    try:
        for entry in entries:
            url = entry["official_url"]
            if url not in pages:
                pages[url] = _page(url, out, rules, fetch, sleep, archives, log)
            result = _parse_entry(entry, pages[url], event_rows)
            _fetch_items(result["items"], downloads, rules, fetch, out, sleep, log)
            rows.extend(_entry_rows(entry, pages[url], result, downloads, rules))
    finally:
        merged = merge_rows(read_manifest(out), rows)
        write_manifest(out, merged)
        page_rows = {row["official_url"]: row for row in _read_jsonl(out, "pages.jsonl")}
        page_rows.update({url: {key: value for key, value in page.items() if key != "raw"}
                          for url, page in pages.items()})
        _write_jsonl(out, "pages.jsonl", list(page_rows.values()))
        summary = {"started_at": started, "finished_at": _now(), "notices": len(document["data"]["notices"]),
                   "entries": len(entries), "processed_entries": len({_group(row) for row in rows}),
                   "pages": len(pages), "rows": len(merged), "attachment_urls": len(downloads),
                   "status": dict(Counter(row["status"] for row in merged)),
                   "settings": {"interval_seconds": INTERVAL, "retries": RETRIES, "max_bytes": MAX_BYTES,
                                "page_hosts": sorted(PAGE_HOSTS), "file_hosts": sorted(FILE_HOSTS),
                                "event_archive": str(event_archive),
                                "welfare_archive": str(welfare_archive) if welfare_archive else None}}
        out.write(None, "collect.json", (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return summary


# --- 보완 수집(브라우저·링크 누르기·큰 파일) ---

def _plan(row: dict, shared: set[str]) -> tuple[str, int] | None:
    """1차에서 받지 못했거나 다시 확인할 항목을 받을 방법과 크기 한도. 받을 방법이 없으면 None.

    shared는 브라우저로 받은 파일 가운데 서로 다른 주소가 같은 SHA-256을 가진 해시들이다(이전 방식의 화면 재사용 의심).
    """
    url = row.get("source_url")
    try:
        if row.get("attachment_index") is None or (url and urlsplit(url).hostname not in FILE_HOSTS):
            return None
    except ValueError:
        return None
    status, method, limit = row["status"], row.get("fetch_method"), row.get("size_limit") or MAX_BYTES
    attempts = row.get("attempts", 1)
    if (status in SAVED and method in ("browser", "browser_click") and row.get("fetch_version", 1) < FETCH_VERSION
            and (not row.get("final_url") or (method == "browser" and row["final_url"] != url)
                 or row.get("sha256") in shared or method == "browser_click")):
        return method, limit  # 이전 방식으로 받은 의심 항목은 고친 방식으로 다시 받아 확인한다.
    if status == "skipped_image":  # 본문 이미지를 받지 않던 이전 collect 기록
        return ("browser" if row.get("robots") == "disallowed" else "http"), MAX_BYTES
    if status == "skipped_robots" or (status == "failed" and method == "http" and (
            row.get("reason") in ("HTTP 401", "HTTP 403") or row.get("format_by_header") in FAILED_FORMATS)):
        return "browser", MAX_BYTES  # robots 차단, 또는 세션·스크립트가 필요한 것으로 보이는 응답
    if status == "failed" and row.get("retryable") and attempts < MAX_ATTEMPTS and method:
        return method, limit  # 연결·브라우저 일시 오류
    if status == "no_url" and row.get("kind") == "attachment" and row.get("label") and row.get("page_status") == "fetched":
        return "browser_click", MAX_BYTES  # 주소를 만들 수 없는 스크립트 링크는 원문 페이지에서 눌러 주소를 얻는다.
    if status == "too_large" and limit < LARGE_MAX_BYTES:
        return method or "http", LARGE_MAX_BYTES
    return None


def _shared_hashes(rows: list[dict]) -> set[str]:
    urls: dict[str, set] = defaultdict(set)
    for row in rows:
        if row["status"] in SAVED and row.get("fetch_method") == "browser" and row.get("sha256"):
            urls[row["sha256"]].add(row.get("source_url"))
    return {digest for digest, sources in urls.items() if len(sources) > 1}


def _reverify(out: OutputDir, row: dict) -> None:
    """저장 파일을 다시 읽어 해시를 대조하고 지금 기준으로 형식·상태를 다시 정한다(요청 없음). 파일 이름은 바꾸지 않는다."""
    name = (row.get("file") or "").removeprefix("files/")
    raw = out.read("files", name, LARGE_MAX_BYTES) if name else None
    if raw is None or hashlib.sha256(raw).hexdigest() != row.get("sha256"):
        row.update(status="failed", reason="저장 파일이 없거나 해시가 기록과 다릅니다.", retryable=True)
        return
    fields = {}
    fmt, status = _judge(raw, fields)
    by_name = name_format(row.get("label")) or name_format(row.get("server_filename"))
    row.update(format_by_header=fmt, zip_entries=fields["zip_entries"], status=status,
               format_match=None if by_name is None else by_name == fmt)
    if status == "failed":
        row["reason"] = "첨부 대신 오류 응답 형식입니다(다시 판정)."


def complete(out: OutputDir, *, browser_factory, fetch=fetch_url, sleep=time.sleep, log=lambda message: None) -> dict:
    """collect 결과에서 받지 못한 첨부를 보완해 manifest를 고친다. 바꾸기 전 manifest는 manifest.prev.jsonl로 남는다.

    robots 차단·401·403·오류 응답은 브라우저, 주소 없는 스크립트 링크는 원문 페이지에서 눌러 얻은 주소, 8MiB 초과는
    같은 방법으로 50MiB까지 다시 받는다. 한 항목이 차례로 여러 단계를 거칠 수 있다(예: 브라우저 → 큰 파일).
    """
    rows = read_manifest(out)
    rules = {host: _saved_robots(out, host) for host in sorted(PAGE_HOSTS | FILE_HOSTS)}
    for row in rows:  # 지금 기준으로 robots 판정·형식·상태를 다시 채운다(요청 없음).
        row["robots"] = robots_verdict(rules, row.get("source_url"))
        row.setdefault("fetch_method", "http" if row["status"] in ("saved", "too_large", "failed") else None)
        if row["status"] in SAVED:
            _reverify(out, row)
    shared = _shared_hashes(rows)
    done: dict[tuple, dict] = {}
    stages: Counter = Counter()
    browser, browser_errors = None, 0
    try:
        for row in rows:
            tried: set[tuple] = set()
            for _ in range(3):  # 단계는 http → browser → 큰 파일처럼 한 방향으로만 넘어간다.
                plan = _plan(row, shared)
                if plan is None:
                    break
                method, limit = plan
                rechecking = row["status"] in SAVED
                url = row.get("source_url")
                key = (method, limit, (row["official_url"], row["label"]) if method == "browser_click" else url)
                if key in tried:
                    break  # 같은 실행에서 같은 요청은 한 번만 시도한다(일시 오류는 다음 실행에서).
                tried.add(key)
                if key not in done:
                    if method == "http":
                        done[key] = _download(fetch, url, out, sleep, limit, host_interval(rules, url, INTERVAL))
                    else:
                        browser = browser or browser_factory()
                        if method == "browser_click":
                            done[key] = _click_fetch(browser, row, rules, fetch, out, sleep, limit)
                        else:
                            done[key] = _browser_fetch(lambda size: browser.download(url, size), method, out, sleep,
                                                       limit, url, host_interval(rules, url, BROWSER_INTERVAL))
                        if str(done[key].get("reason") or "").startswith("브라우저 오류"):
                            browser.quit()  # 죽었을 수 있는 세션은 버리고 다음 항목에서 새로 띄운다.
                            browser, browser_errors = None, browser_errors + 1
                            if browser_errors >= 3:
                                raise ValueError("브라우저 오류가 거듭되어 보완 수집을 멈춥니다.")
                        else:
                            browser_errors = 0
                    stages[f"{method}{'_large' if limit == LARGE_MAX_BYTES else ''}:{done[key]['status']}"] += 1
                    log(f"보완 {len(done)}: {method} {limit} {done[key]['status']} {done[key]['format_by_header']}")
                row["attempts"] = row.get("attempts", 1) + 1
                outcome = done[key]
                if rechecking and outcome["status"] not in SAVED and outcome.get("retryable"):
                    row["recheck_error"] = outcome["reason"]  # 일시 오류면 기존 저장 줄을 두고 다음 실행에서 다시 확인한다.
                    break
                if rechecking and outcome.get("sha256") != row.get("sha256"):
                    row["previous_sha256"] = row.get("sha256")
                row.update(_outcome_fields(row.get("label"), outcome))
                row.pop("recheck_error", None)
                row["robots"] = robots_verdict(rules, row.get("source_url") or row.get("final_url"))
            row["personal_data_suspected"] = personal_data_suspected(row)  # 최종 파일 이름까지 반영해 다시 판정한다.
    finally:
        if browser is not None:
            browser.quit()
        write_manifest(out, rows)  # 중간에 멈춰도 그때까지 받은 결과를 남긴다.
    return {"requested": len(done), "by_stage_status": dict(stages)}


def _click_fetch(browser, row: dict, rules: dict, fetch, out: OutputDir, sleep, limit: int) -> dict:
    """원문 페이지에서 링크를 눌러 페이지 스크립트가 넘기는 인자로 주소를 얻고, 그 주소는 확인된 경로로 받는다."""
    result = _result("browser_click", limit)
    sleep(host_interval(rules, row["official_url"], BROWSER_INTERVAL))
    try:
        url = browser.click(row["official_url"], row["label"])
    except ValueError as error:
        result.update(reason=str(error), retryable=isinstance(error, BrowserError))
        if isinstance(error, (RejectedHost, RejectedURL)):
            result["status"] = "rejected_host" if isinstance(error, RejectedHost) else "rejected_url"
        return result
    if robots_verdict(rules, url) == "disallowed":
        outcome = _browser_fetch(lambda size: browser.download(url, size), "browser", out, sleep, limit, url,
                                 host_interval(rules, url, BROWSER_INTERVAL))
    else:
        outcome = _download(fetch, url, out, sleep, limit, host_interval(rules, url, INTERVAL))
    return {**outcome, "fetch_method": "browser_click", "fetch_version": FETCH_VERSION}


# 첨부는 화면으로 열지 않는다. 스크립트 없는 같은 출처 문서에서 요청 주소를 그대로 받아 스트림을 한도+1바이트까지만 읽는다.
_BROWSER_FETCH = """
const [url, limit, done] = arguments;
(async () => {
  const response = await fetch(url, {credentials: "include", redirect: "manual", cache: "no-store"});
  if (response.type === "opaqueredirect") return done({error: "리디렉션 응답"});
  const reader = response.body && response.body.getReader();
  const declared = Number(response.headers.get("content-length") || 0);
  if (declared > limit) {
    if (reader) await reader.cancel();
    return done({status: response.status, url: response.url, too_large: declared});
  }
  const chunks = [];
  let size = 0;
  while (reader) {
    const {done: end, value} = await reader.read();
    if (end) break;
    size += value.length;
    if (size > limit) {
      await reader.cancel();
      return done({status: response.status, url: response.url, too_large: size});
    }
    chunks.push(value);
  }
  let binary = "";
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i += 32768) binary += String.fromCharCode(...chunk.subarray(i, i + 32768));
  }
  done({status: response.status, url: response.url, type: response.headers.get("content-type"),
        disposition: response.headers.get("content-disposition"), body: btoa(binary)});
})().catch((error) => done({error: String(error)}));
"""
# 표기 이름이 같은 링크 하나를 찾아, 페이지의 goDownload를 인자 기록 함수로 바꾼 뒤 누른다(이동·내려받기 없음).
_CAPTURE_CLICK = """
const [label, done] = arguments;
const links = [...document.querySelectorAll("a")].filter(
  (a) => a.textContent.split(/\\s+/).filter(Boolean).join(" ") === label);
if (links.length !== 1) return done({error: `표기 이름이 같은 링크가 ${links.length}개입니다.`});
if (typeof window.goDownload !== "function") return done({error: "goDownload가 없는 페이지입니다."});
const source = String(window.goDownload);
const calls = [];
window.goDownload = (...args) => { calls.push(args.map(String)); };
window.open = () => null;
links[0].click();
setTimeout(() => done({source, calls}), 1000);
"""
_WEBRTC_PREFS = {"webrtc.ip_handling_policy": "disable_non_proxied_udp", "webrtc.multiple_routes_enabled": False,
                 "webrtc.nonproxied_udp_enabled": False}


def browser_arguments(addresses: dict[str, str]) -> list[str]:
    """허용 호스트만 확인한 공인 IP로 풀고(나머지 이름은 NOTFOUND), https·443 밖과 IP 직접 요청은 닿지 않는 프록시로 보낸다."""
    hosts = sorted(addresses)
    mapped = [f"MAP {host} {'[' + addresses[host] + ']' if ':' in addresses[host] else addresses[host]}"
              for host in hosts]
    return ["--headless=new",
            "--host-resolver-rules=" + ", ".join([*mapped, "MAP * ~NOTFOUND"]),
            "--proxy-server=http://127.0.0.1:1",
            "--proxy-bypass-list=" + ";".join([*(f"https://{host}:443" for host in hosts), "<-loopback>"])]


def click_url(source: str, calls: list) -> str:
    """기록한 goDownload 인자로 페이지 스크립트와 같은 주소를 만든다(encodeURI 규칙). 함수 본문이 다르면 받지 않는다."""
    if GOSI_DOWNLOAD_URL not in source or source.count("encodeURI(") != 3 or len(calls) != 1 or len(calls[0]) != 3:
        raise ValueError("링크가 알려진 goDownload 호출 한 번이 아닙니다.")
    user, system, path = (quote(value, safe=_URI_SAFE) for value in calls[0])
    return checked_url(f"{GOSI_DOWNLOAD_URL}?user_file_nm={user}&sys_file_nm={system}&file_path={path}", FILE_HOSTS)


class ChromeDownloader:
    """설치된 Chrome을 헤드리스로 띄운다. 드라이버는 Selenium Manager가 고른다(선택 의존성, README 참고).

    첨부는 화면으로 열지 않고, 내려받기 관리자는 쓰지 않는다(거부). 같은 출처의 스크립트 없는 문서(robots.txt)에서
    요청 주소를 fetch로 받으며, 스크립트가 도는 화면은 링크를 눌러야 하는 원문 페이지뿐이다.
    """

    def __init__(self, driver=None, error: type[Exception] | None = None, sleep=time.sleep):
        if driver is None:
            from selenium import webdriver
            from selenium.common.exceptions import WebDriverException

            options = webdriver.ChromeOptions()
            addresses = {host: public_address(host) for host in sorted(PAGE_HOSTS | FILE_HOSTS)}
            for argument in browser_arguments(addresses):
                options.add_argument(argument)
            options.add_experimental_option("prefs", {**_WEBRTC_PREFS, "download.prompt_for_download": False})
            driver, error = webdriver.Chrome(options=options), WebDriverException
        self.driver, self.error, self.sleep = driver, error or Exception, sleep
        self.driver.execute_cdp_cmd("Browser.setDownloadBehavior", {"behavior": "deny"})
        self.driver.set_page_load_timeout(60)
        self.driver.set_script_timeout(180)
        self.context: str | None = None

    def _open_context(self, host: str) -> None:
        target = f"https://{host}/robots.txt"
        if self.context != host:
            self.context = None
            self.driver.get("about:blank")
            try:
                self.driver.get(target)
            except self.error:
                # 리디렉션(eminwon·복지로 robots.txt)이나 차단된 이동은 다시 해도 같으므로 확정 실패로 남긴다.
                raise ValueError(f"{host}에서 첨부를 읽을 같은 출처 문서를 열 수 없습니다.") from None
            self.sleep(BROWSER_INTERVAL)  # 같은 호스트에 바로 이어 요청하지 않는다.
        if (self.driver.current_url != target
                or self.driver.execute_script("return document.contentType") != "text/plain"):
            self.context = None
            raise ValueError(f"{host}에서 첨부를 읽을 스크립트 없는 같은 출처 문서를 열 수 없습니다.")
        self.context = host

    def download(self, url: str, limit: int) -> dict:
        url = checked_url(url, FILE_HOSTS)
        try:
            self._open_context(urlsplit(url).hostname)
            got = self.driver.execute_async_script(_BROWSER_FETCH, url, limit)
        except self.error as error:
            self.context = None
            raise BrowserError(f"브라우저 오류: {type(error).__name__}") from None
        if not isinstance(got, dict) or got.get("error"):
            raise BrowserError(f"브라우저 요청 실패: {got.get('error') if isinstance(got, dict) else got}")
        if got.get("url") != url:
            raise RejectedHost("요청한 주소와 다른 주소의 응답입니다.")
        if got.get("too_large"):
            raise ValueError("브라우저 응답이 허용 크기를 초과했습니다.")
        if got.get("status") != 200:
            raise ValueError(f"HTTP {got.get('status')}")
        return {"raw": base64.b64decode(got["body"]), "content_type": got.get("type"),
                "disposition": got.get("disposition"), "final_url": url}

    def click(self, page_url: str, label: str) -> str:
        page_url = checked_url(page_url, PAGE_HOSTS)
        try:
            self.context = None
            self.driver.get("about:blank")
            self.driver.get(page_url)
            if self.driver.current_url != page_url:
                raise RejectedHost("원문 페이지가 다른 주소로 이동했습니다.")
            got = self.driver.execute_async_script(_CAPTURE_CLICK, label)
            self.driver.get("about:blank")
        except self.error as error:
            raise BrowserError(f"브라우저 오류: {type(error).__name__}") from None
        if not isinstance(got, dict) or got.get("error"):
            raise ValueError(f"원문 페이지에서 링크를 누를 수 없습니다: {got.get('error') if isinstance(got, dict) else got}")
        return click_url(got.get("source") or "", got.get("calls") or [])

    def quit(self) -> None:
        self.driver.quit()


# --- 보고서 ---

def summarize(rows: list[dict], expected: list[str] = ()) -> dict:
    """개인정보 의심 줄은 건수만 세고 표기 이름·주소 같은 세부는 목록에 싣지 않는다."""
    files = [row for row in rows if row["attachment_index"] is not None]
    saved = {row["sha256"]: row for row in files if row["status"] in SAVED}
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
    mismatches = {(row["source_url"], row["label"]): row for row in files if row.get("format_match") is False}
    failures = {(row["official_url"], row.get("source_url")): row for row in rows
                if row["status"] in ("page_failed", "parse_failed")}
    failures.update({key: row for key, row in items.items() if row["status"] not in SAVED})

    def stage(row: dict) -> str:
        return f"{row.get('fetch_method')}{'_large' if row.get('size_limit') == LARGE_MAX_BYTES else ''}"

    def public(found: dict) -> list[dict]:
        return [row for row in found.values() if not row.get("personal_data_suspected")]

    return {
        "notices": len({row["event_id"] for row in rows if row["event_id"]}),
        "document_versions": len({row["document_version_id"] for row in rows if row["document_version_id"]}),
        "official_urls": len(by_page),
        "rows_by_status": dict(Counter(row["status"] for row in rows)),
        "file_rows_by_kind": dict(Counter(row["kind"] for row in files)),
        "items": len(items),
        "items_by_kind_status": dict(Counter(f"{row['kind']}:{row['status']}" for row in items.values())),
        "saved_items_by_stage": dict(Counter(stage(row) for row in items.values() if row["status"] in SAVED)),
        "unresolved_by_reason": dict(Counter(f"{row['kind']}:{row['status']}:{stage(row)}:{row.get('reason')}"
                                             for row in items.values() if row["status"] not in SAVED)),
        "items_by_robots": dict(Counter(str(row.get("robots")) for row in items.values())),
        "saved_files": len(saved),
        "saved_files_by_kind": dict(Counter(row["kind"] for row in saved.values())),
        "saved_bytes": sum(row["bytes"] for row in saved.values()),
        "personal_data_suspected_rows": sum(1 for row in rows if row.get("personal_data_suspected")),
        "personal_data_suspected_files": len({row["sha256"] for row in files
                                              if row.get("personal_data_suspected") and row["status"] in SAVED}),
        "formats": dict(sorted(formats.items(), key=lambda item: -item[1]["files"])),
        "extension_formats": dict(Counter(str(row.get("format_by_extension")) for row in items.values())),
        "pages_by_board": dict(Counter(row["board"] for row in by_page.values())),
        "parsers": dict(Counter(str(row.get("parser")) for row in by_page.values())),
        "parser_notes": sorted({(row["board"], row["parser_error"]) for row in rows
                                if row.get("parser_error") and not row.get("personal_data_suspected")}),
        "mismatches": [{key: row.get(key) for key in ("official_url", "kind", "label", "server_filename",
                                                         "format_by_extension", "format_by_header", "file")}
                       for row in public(mismatches)],
        "mismatches_personal": len(mismatches) - len(public(mismatches)),
        "failures": [{key: row.get(key) for key in ("official_url", "board", "kind", "label", "source_url", "status",
                                                    "fetch_method", "size_limit", "bytes", "reason")}
                     for row in public(failures)],
        "failures_personal": len(failures) - len(public(failures)),
        "expected": {digest: sorted({row["file"] for row in files if row["sha256"] == digest}) for digest in expected},
    }


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    parser.add_argument("--private-root", type=Path, default=PRIVATE_ROOT,
                        help="출력 폴더를 둘 data/private 루트(기본: 이 저장소). worktree에서 본 저장소에 쓸 때만 지정")
    commands = parser.add_subparsers(dest="action", required=True, parser_class=CollectionArguments)
    run = commands.add_parser("collect", help="공개 공지의 원문 첨부를 HTTP로 내려받아 manifest.jsonl을 쓴다.")
    run.add_argument("--out", required=True, type=Path, help="data/private 루트 바로 아래 폴더")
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
        with OutputDir(args.out, args.private_root) as out:
            if args.action == "collect":
                document_raw = _request(fetch_url, API_URL, {}, lambda _: None)
                result = collect(out, document_raw, event_archive=args.event_archive,
                                 welfare_archive=args.welfare_archive, extra_urls=args.extra_url, log=log)
            elif args.action == "complete":
                result = complete(out, browser_factory=ChromeDownloader, log=log)
            else:
                result = summarize(read_manifest(out), args.expect)
                out.write(None, "summary.json", (json.dumps(result, ensure_ascii=False, indent=2) + "\n").encode())
    except (ValueError, OSError, ImportError) as error:
        print(f"첨부 수집 실패: {error}", file=sys.stderr)
        return 1
    print(json.dumps({key: value for key, value in result.items() if not isinstance(value, list)},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
