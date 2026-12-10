"""운영 시민 공지가 가리키는 원문 게시글의 첨부를 모두 내려받아 보관하고 공지·원문·첨부 연결 목록과 형식 보고서를 만든다.

collect: 공개 API의 공지·원문 목록을 받아 원문 페이지마다 기존 파서(없거나 거부하면 범용 링크 추출)로 첨부를 뽑고,
허용 호스트의 첨부·본문 이미지를 순차로 내려받아 SHA-256 이름으로 한 번만 저장한다. 부모 HTML도 함께 보관한다.
complete: robots가 막았거나 HTTP로 받지 못한(401·403·오류 화면) 첨부는 헤드리스 Chrome(Selenium)으로,
8MiB를 넘은 첨부는 50MiB 한도로 다시 받는다. 브라우저는 첨부·원문을 화면으로 열지 않는다.
report: manifest.jsonl을 읽어 형식별 건수·크기·불일치·실패와 기대 해시 대조 결과를 쓴다.
내려받은 파일은 형식 판정만 하고 열거나 실행하지 않는다(압축·OLE는 목차와 형식 표식만 읽는다).
모든 출력은 승인된 data/private 루트 바로 아래 폴더에만 쓴다.
"""

import argparse
import base64
import codecs
import errno
import fcntl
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
import shutil
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time
from urllib.parse import parse_qs, quote, unquote, unquote_plus, urljoin, urlsplit, urlunsplit
from zipfile import ZIP_STORED, ZipFile

from . import robots
from .__main__ import decode_input
from .capture import private_stat
from .cli import CollectionArguments
from .edu_courses import parse_course_detail
from .events import parse_event_detail
from .gosi_notices import _DOWNLOAD_URL as GOSI_DOWNLOAD_URL, _URI_SAFE, parse_gosi_attachments
from .libraries import parse_board_media, parse_library_media
from .media import HWPX_MIME, SIGNATURES
from .official_web import BOARDS, DETAIL_MAX_BYTES, OFFICIAL_ORIGIN, SourceHTTPError, _fetch
from .welfare_api import parse_detail as parse_welfare_detail

API_URL = "https://noctide.dev/api/v1/citizen/notices"
PAGE_HOSTS = frozenset({"www.anseong.go.kr", "reservation.anseong.go.kr"})
# 복지로 상세 화면은 스크립트로 그려지므로 보관한 복지 API 상세의 서식·자료 주소를 첨부로 받는다(2026-12-05 지시).
WELFARE_HOST = "www.bokjiro.go.kr"
# 안성미디어센터 강좌에 대응한 공지(19건)에는 강좌 번호도 첨부 링크도 없다. 누리집 내부 강좌 목록 API(공식 공개 API 아님)에서 공지 제목·
# 일정과 맞는 강좌 하나를 골라 본문 포스터만 받는다(2026-12-10 지시). 선발 순위·재료비가 포스터에만 있었다.
ASMEDIA_HOST = "www.asmedia.or.kr"
ASMEDIA_CATALOG_URL = f"https://{ASMEDIA_HOST}/api/catalogs?type=edu"
ASMEDIA_KIND = "asmedia-edu"
# 체육시설 예약 누리집은 원문을 받는 같은 시 공식 누리집이라 본문 이미지·첨부도 받는다(2026-12-05 재추출에서 확인).
FILE_HOSTS = frozenset({"www.anseong.go.kr", "eminwon.anseong.go.kr", "reservation.anseong.go.kr", WELFARE_HOST})
# 미디어센터는 고른 강좌의 포스터 줄(origin=asmedia)에만 연다. 다른 원문의 링크·옛 폴더의 수집 범위는 넓히지 않는다.
ROBOTS_HOSTS = PAGE_HOSTS | FILE_HOSTS | {ASMEDIA_HOST}


def _file_hosts(origin: str | None) -> frozenset[str]:
    return frozenset({ASMEDIA_HOST}) if origin == "asmedia" else FILE_HOSTS


def _robot_hosts(entry_rules: int) -> frozenset[str]:
    """미디어센터 robots는 그 묶음을 고르는 규칙(3) 이상의 폴더에서만 본다. 옛 폴더의 줄은 판정이 바뀌지 않는다."""
    return ROBOTS_HOSTS if entry_rules >= 3 else PAGE_HOSTS | FILE_HOSTS
INTERVAL = 0.8  # 요청 사이 최소 간격(초). robots.txt의 Crawl-delay가 더 길면 그 값을 쓴다. 요청은 하나씩 보낸다.
BROWSER_INTERVAL = 1.5  # 브라우저 요청 사이 최소 간격(초). 브라우저도 한 번에 하나만 요청한다.
RETRIES = 2
MAX_ATTEMPTS = 3  # 일시 실패(연결·브라우저 오류)를 보완 단계에서 다시 시도하는 전체 횟수
MAX_BYTES = DETAIL_MAX_BYTES  # 기존 매체 보관 한도(파일당 8MiB)를 따른다.
ARCHIVE_TOTAL_BYTES = 256 * 1024 * 1024  # 보관 묶음 하나를 메모리에 올리는 총량 한도(실제 묶음은 수 MiB다)
ZIP_ENTRY_LIMIT = 500  # manifest에 남길 ZIP 항목 이름 수 한도
LARGE_MAX_BYTES = 50 * 1024 * 1024  # 8MiB를 넘은 첨부만 보완 단계에서 이 한도로 다시 받는다(2026-12-05 지시).
SAVED = ("saved", "saved_unverified")
# 시청 보안 장비가 개인정보가 들었다고 본 파일을 막을 때 내는 403 화면의 문구(2026-12-10 실측 제목 `L7 - 개인정보보호 차단 안내`).
# 이 화면은 다른 주소로 돌아가 받지 않는다. 그 파일을 쓸지는 사람이 원문을 보고 정한다.
_PERSONAL_BLOCK_TEXT = "개인정보보호 차단 안내"
PERSONAL_BLOCK = "HTTP 403 개인정보 차단 화면"
# 브라우저가 첨부를 읽을 같은 출처 빈 문서의 경로. 이 주소는 수집기가 직접 응답하므로 네트워크로 나가지 않는다.
CONTEXT_PATH = "/__yeogi_it_context__"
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
    """원문 주소의 게시판·페이지 종류. 안성시 누리집 밖은 호스트 이름을 쓴다.

    게시판 종류와 같은 이름의 외부 호스트(`https://event-api/…`)는 그 종류로 보지 않는다. 행사 보관본 연결 등 공식
    종류는 스킴·포트까지 공식 주소(https·기본 포트)일 때만 정한다. 미디어센터 강좌 목록은 수집기가 만든 그 주소일 때만이다.
    """
    if url == ASMEDIA_CATALOG_URL:
        return ASMEDIA_KIND
    parts = urlsplit(url)
    if parts.hostname != "www.anseong.go.kr" or parts.scheme != "https" or parts.netloc != parts.hostname:
        host = parts.hostname or "unknown"
        return "기타 호스트" if host in _KINDS.values() or host in ("other", ASMEDIA_KIND) else host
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
FAILED_FORMATS = frozenset({"html", "json", "json_unchecked", "empty"})
UNVERIFIED_FORMATS = frozenset({"text", "xml", "unknown", "ole", "zip_broken"})
_EXTENSION_ALIASES = {"jpg": "jpeg", "jpe": "jpeg", "tif": "tiff"}
_SIZE_SUFFIX = re.compile(r"\s*\[[^\]]*\]\s*$")


def _zip_format(raw: bytes) -> str:
    """중앙 디렉터리와, 압축 없이 저장된 mimetype 항목 본문(최대 256바이트)만 읽는다.

    압축된 항목은 풀지 않으므로 mimetype이 압축돼 있으면 세부 형식을 정하지 않는다.
    """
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
    """OLE 머리·FAT·디렉터리 섹터만 읽어 스트림 항목의 이름을 모은다. 구조가 맞지 않으면 None."""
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
            # 항목 유형 2(스트림)만 인정한다. 저장소(1)·루트(5)·미사용 슬롯(0)에 남은 이름은 형식 근거가 아니다.
            if block[offset + 66] == 2 and 2 <= length <= 64 and length % 2 == 0:
                names.add(block[offset:offset + length - 2].decode("utf-16-le", "replace"))
        number = fat[number] if number < len(fat) else _OLE_END
    return names


def _ole_format(raw: bytes) -> str:
    names = _ole_names(raw) or set()
    found = [fmt for fmt, marks in _OLE_STREAMS if any(mark in names for mark in marks)]
    return found[0] if len(found) == 1 else "ole"


def _is_json(raw: bytes) -> bool | None:
    """오류 응답인지 실제로 해석해 본다(정수는 변환하지 않음). 1MiB를 넘거나 너무 깊어 확인하지 못하면 None(판정 유보)."""
    if len(raw) > 1024 * 1024:
        return None
    try:
        json.loads(raw.decode("utf-8-sig"), parse_int=str, parse_constant=_reject_constant)
    except RecursionError:
        return None
    except ValueError:  # UnicodeDecodeError·JSONDecodeError·비표준 상수
        return False
    return True


def _reject_constant(name: str):
    raise ValueError(f"표준 JSON이 아닌 상수 {name}")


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
    if head.startswith((b"{", b"[")) and (verdict := _is_json(raw)) is not False:
        return "json" if verdict else "json_unchecked"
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
# javascript: 주소를 실행할 때 브라우저가 바꾸는 글자(퍼센트 디코딩·역슬래시 이스케이프·제어 문자 제거)
_SCRIPT_ARGUMENT_UNSAFE = re.compile(r"[%\\\x00-\x1f\x7f]")
_FILE_LINK = re.compile(r"\.(?:pdf|hwpx?|hwt|docx?|xlsx?|pptx?|zip|jpe?g|png|gif|bmp)$", re.I)
_IMAGE_LINK = re.compile(r"\.(?:jpe?g|png|gif|bmp)$", re.I)
# 사이트 공통 머리·꼬리·메뉴 영역(누리집 이용 정책 문서·로고 등). 이 안의 링크·이미지는 공지 첨부가 아니다.
_CHROME_TAGS = frozenset({"header", "footer", "nav"})
_CHROME_NAMES = frozenset({"header", "footer", "gnb", "lnb", "snb", "nav", "skip", "quick", "util", "sitemap"})
# 화면에 보이지 않는 하위 트리(숨김 표시·템플릿·스크립트). 그 안의 링크·이미지·글자는 후보와 표기 이름에 넣지 않는다.
_HIDDEN_TAGS = frozenset({"template", "script", "style", "noscript"})
_HIDDEN_DECLARATIONS = {("display", "none"), ("visibility", "hidden"), ("visibility", "collapse"),
                        ("content-visibility", "hidden")}


def _declarations(style: str) -> list[str]:
    """style 속성을 선언으로 나눈다. 따옴표 밖의 CSS 주석만 빼고, 따옴표 안의 `;`·`/*`는 글자로 둔다."""
    declarations, current, quote, index = [], [], None, 0
    while index < len(style):
        char = style[index]
        if char == "\\":  # 문자열 안팎 모두 이스케이프는 다음 글자까지 한 덩어리다(`O\'Brien`의 `\'`는 문자열을 열지 않음).
            current.append(style[index:index + 2])
            index += 2
            continue
        if quote is not None:
            current.append(char)
            index += 1
            quote = None if char == quote else quote
            continue
        if style.startswith("/*", index):
            end = style.find("*/", index + 2)
            index = len(style) if end < 0 else end + 2
            current.append(" ")
            continue
        if char == ";":
            declarations.append("".join(current))
            current = []
        else:
            current.append(char)
            quote = char if char in "'\"" else None
        index += 1
    return [*declarations, "".join(current)]


def _hidden_style(style: str) -> bool:
    """style 속성의 선언 가운데 화면에서 감추는 것이 있는지 본다. CSS 주석은 빼고 속성 이름은 정확히 맞춘다
    (`--display:none` 같은 사용자 정의 속성은 감추지 않는다)."""
    for declaration in _declarations(style):
        name, _, value = declaration.partition(":")
        if (name.strip().lower(), value.split("!")[0].strip().lower()) in _HIDDEN_DECLARATIONS:
            return True
    return False
_VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track",
                        "wbr"})
# 사이트 공통 이미지 장식(로고·아이콘·버튼·배너·공공누리 표시 등)이 놓이는 경로와 파일 이름. 문서 링크에는 쓰지 않는다.
_DECORATION = re.compile(r"/(?:img|images|icons?|css|js|fonts?|KOGL)/|/[^/]*(?:logo|icon|ico_|btn|bg_|bullet|arrow|"
                         r"blank|noimage|no_image|spacer|banner|loading)[^/]*$", re.I)


def go_download_url(arguments: tuple[str, str, str]) -> str | None:
    """원문 HTML의 `goDownload('…','…','…')` 인자로 페이지 스크립트와 같은 주소(encodeURI 규칙)를 만든다.

    브라우저가 javascript: 주소를 실행하며 바꾸는 글자가 있으면 결과가 갈리므로 만들지 않는다. 그 밖의 글자는 브라우저가
    넘기는 인자와 같다(누르지 않고 같은 주소를 얻는다).
    """
    if any(_SCRIPT_ARGUMENT_UNSAFE.search(value) for value in arguments):
        return None
    try:
        user, system, path = (quote(value, safe=_URI_SAFE) for value in arguments)
        return checked_url(f"{GOSI_DOWNLOAD_URL}?user_file_nm={user}&sys_file_nm={system}&file_path={path}", FILE_HOSTS)
    except (UnicodeEncodeError, RejectedURL):
        return None


def _joined(page_url: str, value: str) -> str | None:
    try:
        return urljoin(page_url, value)
    except ValueError:  # 해석할 수 없는 주소는 주소 없는 후보로 남긴다.
        return None


def _content_url(page_url: str, value: str, decoration: bool = True) -> str | None:
    """같은 누리집의 본문 이미지·파일 주소만 후보로 둔다. 외부 지도 타일·CDN과 (decoration이면) 이미지 장식은 뺀다."""
    try:
        url = urljoin(page_url, value)
        parts = urlsplit(url)
    except ValueError:
        return None
    if parts.hostname not in PAGE_HOSTS | FILE_HOSTS:
        return None
    if decoration and _DECORATION.search(parts.path):
        return None
    # 브라우저처럼 공백과 ASCII 밖 글자(한글 파일 이름 등)만 UTF-8 퍼센트 인코딩한다. 역슬래시·제어 문자는 그대로 두어
    # 주소 검사(checked_url)에서 거부되게 한다.
    return re.sub(r"[ \x80-\U0010ffff]", lambda match: quote(match.group(), safe=""), url)


class _LinkParser(HTMLParser):
    """기존 파서가 없는 페이지의 범용 추출.

    내려받기 스크립트(`fn_egov_downFile`·`goDownload`)·`FileDown.do` 링크, 같은 누리집의 직접 파일 링크와 본문 이미지를
    후보로 둔다. 사이트 머리·꼬리·메뉴 영역과 화면에 보이지 않는 하위 트리(hidden·aria-hidden·display:none·template·script
    등)는 링크·이미지·표기 글자 모두 보지 않는다. 주소 검증은 내려받을 때 기존 규칙(checked_url·robots·한도)을 그대로
    적용한다.
    """

    def __init__(self, page_url: str):
        super().__init__(convert_charrefs=True)
        self.page_url = page_url
        self.context = "/edu" if urlsplit(page_url).path.startswith("/edu/") else ""
        self.concert = urlsplit(page_url)[1:3] == ("www.anseong.go.kr", "/arthall/concert/view.do")
        self.items: list[dict] = []
        self.seen: set[tuple[str, str]] = set()
        self.anchor: tuple[str | None, list[str], dict] | None = None
        self.skip: list | None = None  # 건너뛰는 영역(머리·꼬리·메뉴·숨김) 안이면 [그 요소의 태그, 같은 태그의 열린 깊이]

    def _add(self, kind: str, url: str | None, label: str | None, **extra) -> None:
        if url is not None:
            if (kind, url) in self.seen:
                return
            self.seen.add((kind, url))
        self.items.append({"kind": kind, "source_url": url, "label": label, **extra})

    def _link(self, values: dict) -> tuple[str | None, dict] | None:
        script = " ".join(value for value in (values.get("onclick"), values.get("href")) if value)
        if match := _DOWN_FILE.search(script):
            return f"{OFFICIAL_ORIGIN}{self.context}/cmm/fms/FileDown.do?atchFileId={match[1]}&fileSn={match[2]}", {}
        if match := _GO_DOWNLOAD.search(script):
            return go_download_url(match.groups()), {"url_source": "script_arguments"}
        href = values.get("href") or ""
        if "/cmm/fms/FileDown.do?" in href:
            return _joined(self.page_url, href), {}
        path = href.split("#")[0].split("?")[0]
        if _FILE_LINK.search(path):
            url = _content_url(self.page_url, href, decoration=bool(_IMAGE_LINK.search(path)))
            return (url, {}) if url else None
        return None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if self.skip is not None and tag == "a" and self.skip[0] == "a":
            self.skip = None  # 숨긴 `<a>`도 새 `<a>`에서 닫힌다. 새 링크는 아래에서 다룬다.
        if self.skip is not None:
            self.skip[1] += tag == self.skip[0]
            return
        if tag == "a":
            self._close_anchor()  # 브라우저는 열린 링크 안의 새 `<a>`에서 앞 링크를 닫는다(`<a …/>`도 여는 태그다).
        names = {*(values.get("class") or "").lower().split(), (values.get("id") or "").lower()}
        # 아트홀 공연 상세의 탭 본문(`div.tap_wrapper`)은 `display: none;`으로 오지만 페이지 스크립트가 첫 탭을 바로 열고
        # 나머지는 탭을 누르면 연다(아트홀 수집기도 탭 본문으로 읽는다). 그래서 공연 상세의 이 칸만 style 숨김을 보지 않는다.
        tab_panel = self.concert and tag == "div" and "tap_wrapper" in (values.get("class") or "").lower().split()
        hidden = ("hidden" in values or (values.get("aria-hidden") or "").lower() == "true"
                  or (not tab_panel and _hidden_style(values.get("style") or "")))
        if tag in _CHROME_TAGS or tag in _HIDDEN_TAGS or ((names & _CHROME_NAMES or hidden) and tag not in _VOID_TAGS):
            self.skip = [tag, 1]
            return
        if hidden:
            return  # 숨긴 이미지 등 빈 요소
        source = values.get("src") or ""
        if tag == "img" and source:
            url = _joined(self.page_url, source) if "imgView.do?" in source else _content_url(self.page_url, source)
            if url is not None:
                self._add("image", url, " ".join((values.get("alt") or "").split()) or None)
        elif tag == "a" and (link := self._link(values)) is not None:
            self.anchor = (link[0], [], link[1])

    def handle_startendtag(self, tag, attrs):
        # 브라우저는 빈 요소가 아닌 태그의 `/>`를 무시하고 여는 태그로 본다(`<template/>…</template>`).
        self.handle_starttag(tag, attrs)
        if tag in _VOID_TAGS:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.anchor is not None and self.skip is None:
            self.anchor[1].append(data)

    def handle_endtag(self, tag):
        if self.skip is not None:
            self.skip[1] -= tag == self.skip[0]
            if self.skip[1] == 0:
                self.skip = None
            return
        if tag == "a":
            self._close_anchor()

    def close(self) -> None:
        super().close()
        self._close_anchor()  # 문서가 열린 링크로 끝나도 그 링크를 후보로 둔다.

    def _close_anchor(self) -> None:
        if self.anchor is not None:
            url, parts, extra = self.anchor
            self.anchor = None
            self._add("attachment", url, " ".join("".join(parts).split()) or None, **extra)


def generic_media(text: str, page_url: str) -> list[dict]:
    parser = _LinkParser(page_url)
    parser.feed(text)
    parser.close()
    return parser.items


def _gosi_item(item: dict) -> dict:
    """기존 고시 파서가 주소를 만들지 않은 링크(`@` 등 좁은 글자 집합 밖)는 그 링크 자신의 인자로 주소를 만든다."""
    url = item["source_url"] or (go_download_url(item["arguments"]) if item["arguments"] else None)
    return {**item, "source_url": url, **({"url_source": "script_arguments"} if url and not item["source_url"] else {})}


def _strict_parser(kind: str, query: dict):
    """기존 수집기의 엄격한 매체·첨부 파서. 이 종류에 파서가 없으면 None."""
    if kind == "gosi":
        return lambda text: [_gosi_item(item) for item in
                             parse_gosi_attachments(text, notice_id=query.get("notAncmtMgtNo", ""))]
    if kind == "library":
        return lambda text: parse_library_media(text, notice_id=query.get("bIdx", ""))
    if kind == "edu-course":
        return lambda text: [{"kind": item["kind"], "source_url": item["url"], "label": item["label"]}
                             for item in parse_course_detail(text, course_id=query.get("eduLctreNo", ""))["media"]]
    if kind in BOARDS:
        return lambda text: parse_board_media(text, board=kind, notice_id=query.get("bIdx", ""))
    return None


def _event_detail(raw: bytes, url: str) -> list[dict]:
    """행사 팝업 상세 JSON의 첨부(attachId·attachFileSn)는 게시판과 같은 FileDown 주소로 받는다.

    기존 행사 파서(`parse_event_detail`)로 요청한 idx와 응답의 idx·제목을 먼저 대조한다(다른 행사·빈 응답 거부).
    """
    event_id = parse_qs(urlsplit(url).query).get("idx", [""])[0]
    parse_event_detail(decode_input(raw, "행사 상세")[0], event_id=event_id)
    row = json.loads(raw)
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


_ASMEDIA_POSTER = re.compile(rf"https://{re.escape(ASMEDIA_HOST)}/api/files/[1-9][0-9]{{0,17}}/download\?mimeType=img")
# 스킴이 있는 주소는 공백·따옴표·꺾쇠·역슬래시 전까지 통째로 하나다(한글 경로·괄호 포함, 다음 스킴 앞에서 끊는다).
# 따옴표·꺾쇠·괄호는 여기서도 아래에서도 ASCII 부호만 경계로 본다(둥근 따옴표·전각 괄호는 글자로 읽는다).
_EXPLICIT_URL = re.compile(r"https?://(?:(?!https?://)[^\s\"'<>\\])+")
# 센터 호스트(뒤에 호스트 글자나 도메인 칸이 이어지지 않음, 한글 칸 포함)와 포트, 바로 이어진 강좌 주소
# `/app/<종류 한 칸>/view/<번호>`. 번호 칸은 숫자뿐이어야 한다: 번호 뒤로 ASCII 기호를 건너 영숫자가 이어지면 파일
# 이름 같은 다른 칸이다(`7abc`·`7.html`·`7+1.html`). 뒤에 붙은 문장 부호·조사(`7.`·`7에서`)는 상관없다.
_CENTER = re.compile(r"(?:www\.)?asmedia\.or\.kr(?![a-z0-9-]|[\w-]*\.\w)(?::[0-9]*)?"
                     r"(?:/app/([^/?#\s\"'<>\\]+)/view/([0-9]+)(?![.~!$&*+;=:@-]*[a-z0-9_%]))?")
# 같은 낱말에서 센터 호스트 앞이 이것이면 다른 주소의 이어진 부분이다: 붙은 호스트 글자, 앞 도메인 칸(한글 칸 포함),
# 전자우편, 다른 호스트(·포트)의 경로 칸(빗금 바로 뒤, 여는 괄호는 건너뜀). 경로는 주소에 쓰는 글자만 이어 읽으므로
# 쉼표·가운뎃점·닫는 괄호·따옴표 뒤는 새 주소다(`(www.anseong.go.kr/a)/(www.asmedia.or.kr)`).
# 다른 호스트는 마지막 칸이 영문 두 글자 이상이거나 한글 최상위 도메인인 이름(`안성시.kr`·`안성.한국`)과 IPv4 주소다.
# IPv4 주소는 다른 글자·칸이 붙지 않은 숫자 네 칸이다. 번호 매긴 글·날짜·판 번호(`1.홈페이지`·`12.25`·`v1.2.3.4`)는 아니다.
_OTHER_ADDRESS = re.compile(r"[a-z0-9][a-z0-9.-]*$|\w\.$|@$"
                            r"|(?:[\w-]+\.(?:[a-z]{2,}|한국|닷컴|닷넷|삼성)|(?<![\w.])(?:[0-9]+\.){3}[0-9]+)"
                            r"(?::[0-9]+)?(?:/[\w.~%!$&*+;=:@/?#-]*)?/[(\[{]*$")
_COURSE_PREFIX = re.compile(r"^\s*[(\[][^)\]]*[)\]]\s*")  # 강좌 이름 앞의 `(원데이)` 같은 괄호
_DATE = re.compile(r"(20[0-9]{2})\s*[-./년]\s*([0-9]{1,2})\s*[-./월]\s*([0-9]{1,2})")


def _texts(value: object):
    """공지 JSON 안의 모든 글(키 제외)."""
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _texts(item)
    elif isinstance(value, str):
        yield value


def _asmedia_refs(notice: dict) -> tuple[bool, list[tuple[str, str]]]:
    """공지 글이 미디어센터 누리집을 적었는지와 적힌 강좌 주소(종류, 번호).

    - 스킴이 있는 주소(`https://…`)는 그 주소의 호스트(사용자 정보 `…@` 뒤)가 센터일 때만 센다. 다른 누리집 주소의 경로에
      든 이름(`https://example.org/안내/www.asmedia.or.kr/…`·`https://example.org/a/(asmedia.or.kr/…)`)은 아니다.
    - 그 밖의 글에서는 같은 낱말(공백 전까지)에서 센터 호스트 앞이 다른 주소의 이어진 부분일 때만 세지 않는다. 호스트 글자가
      바로 붙었거나(`notasmedia.or.kr`·`x.asmedia.or.kr`·`교육.asmedia.or.kr`), 전자우편이거나(`info@asmedia.or.kr`),
      다른 호스트의 경로 칸으로 적힌(빗금 바로 뒤, `example.org/a/(asmedia.or.kr`) 경우다. `-www.asmedia.or.kr`·`URL(www.asmedia.or.kr)`와 쉼표·
      가운뎃점·닫는 괄호·따옴표 뒤(`시청(www.anseong.go.kr/main),센터(www.asmedia.or.kr)`)는 센다.
    - 호스트 뒤 조사·문장 부호·포트(`:443`)는 상관없고, `asmedia.or.kr.evil`·`asmedia.or.kr.예시.kr`처럼 호스트 글자나
      도메인 칸이 이어지면 다른 호스트다.
    - 다른 호스트는 마지막 칸이 영문 두 글자 이상이거나 한글 최상위 도메인(한국·닷컴·닷넷·삼성)인 이름과 IPv4 주소(다른
      글자·칸이 붙지 않은 숫자 네 칸)다. 따옴표·꺾쇠·괄호는 ASCII 부호만 본다(둥근 따옴표·전각 괄호는 글자로 읽음).
    - 강좌 주소는 호스트 바로 뒤 `/app/<종류>/view/<번호>`이고 번호 칸이 숫자뿐일 때만 읽는다. 번호 뒤에 붙은 문장 부호·
      조사는 상관없지만(`7.`·`7에서`), ASCII 기호를 건너 영숫자가 이어지면 다른 칸이다(`7abc`·`7.html`·`7+1.html`).
    """
    mentioned, links = False, set()

    def center(match: re.Match) -> None:
        nonlocal mentioned
        mentioned = True
        if match.group(1):
            links.add((match.group(1), match.group(2)))

    for text in _texts(notice):
        text = text.lower()
        for url in _EXPLICIT_URL.findall(text):
            rest = url.split("://", 1)[1]
            authority = re.split(r"[/?#]", rest, maxsplit=1)[0]
            if match := _CENTER.match(authority.rsplit("@", 1)[-1] + rest[len(authority):]):
                center(match)
        bare = _EXPLICIT_URL.sub(" ", text)
        for match in _CENTER.finditer(bare):
            if not _OTHER_ADDRESS.search(re.split(r"\s", bare[:match.start()])[-1]):
                center(match)
    return mentioned, sorted(links)


def _title_key(title: object) -> str:
    """제목 대조 키: 앞 괄호를 떼고 한글·영문·숫자만 남긴 소문자."""
    return re.sub(r"[^0-9A-Za-z가-힣]", "", _COURSE_PREFIX.sub("", title if isinstance(title, str) else "")).lower()


def notice_dates(value: object) -> list[str]:
    """글 속 날짜(`2026. 12. 12.`·`2026-12-12` 등)를 YYYY-MM-DD로. 없는 날짜는 버린다."""
    found = set()
    for year, month, day in _DATE.findall(json.dumps(value, ensure_ascii=False)):
        try:
            found.add(datetime(int(year), int(month), int(day)).strftime("%Y-%m-%d"))
        except ValueError:
            continue
    return sorted(found)


class _ImageSources(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sources: list[object] = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.sources.append(dict(attrs).get("src"))


def _asmedia_course(raw: bytes, title: str | None, dates: list[str], links: list[list[str]]) -> list[dict]:
    """미디어센터 강좌 목록에서 공지와 맞는 강좌의 본문 포스터.

    제목 키가 같은 강좌가 목록 전체에 하나뿐이고, 교육 강좌이며, 회차 일시가 공지 일정과 겹쳐야 한다. 공지가 센터의 강좌
    주소(`/app/<종류>/view/<번호>`)를 적었으면 그 종류·번호도 같아야 한다. 목록·본문 형식이 바뀌었거나 강좌를 하나로 정할
    수 없으면 ValueError(`parse_failed`)로 남겨 첨부 0건과 구별한다.
    """
    courses = json.loads(raw)
    if not isinstance(courses, list):
        raise ValueError("미디어센터 강좌 목록 형식이 아닙니다.")
    key = _title_key(title)
    same = [course for course in courses if isinstance(course, dict) and key and _title_key(course.get("name")) == key]
    if len(same) != 1:
        raise ValueError(f"미디어센터 강좌 목록에서 제목이 같은 강좌를 하나로 정할 수 없습니다({len(same)}개).")
    course = same[0]
    if course.get("type") != "edu":
        raise ValueError("미디어센터 강좌 목록에서 고른 행이 교육 강좌가 아닙니다.")
    if any(link != ["edu", str(course.get("id"))] for link in links):
        raise ValueError("공지에 적힌 미디어센터 강좌 주소와 제목으로 고른 강좌가 다릅니다.")
    extend = course.get("extend")
    extend = json.loads(extend) if isinstance(extend, str) else extend
    if (not isinstance(extend, dict) or not isinstance(extend.get("contents"), str)
            or not isinstance(extend.get("syllabuses"), list)):
        raise ValueError("미디어센터 강좌 상세 형식이 아닙니다(본문·회차).")
    sessions = [session.get("일시") for session in extend["syllabuses"] if isinstance(session, dict)]
    if not set(dates) & set(notice_dates(sessions)):  # 회차 설명 속 날짜는 보지 않는다.
        raise ValueError("미디어센터 강좌의 회차 일시가 공지 일정과 맞지 않습니다.")
    parser = _ImageSources()
    parser.feed(extend["contents"])
    parser.close()
    if not all(isinstance(src, str) and _ASMEDIA_POSTER.fullmatch(src) for src in parser.sources):
        raise ValueError("미디어센터 강좌 본문 그림 주소 형식이 바뀌었습니다.")
    return [{"kind": "image", "source_url": src, "label": None} for src in dict.fromkeys(parser.sources)]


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


def page_media(url: str, raw: bytes, *, title: str | None = None, event_rows: list[dict] = (),
               dates: list[str] = (), links: list[list[str]] = ()) -> tuple[str, list[dict], str | None]:
    """(사용한 파서, 첨부 후보, 찾은 경로 메모).

    기존 파서가 있는 원문은 그 파서만 쓰고, 거부하면(다른 게시물·없는 게시물·형식 변경) 예외를 그대로 낸다. 번호·게시판을
    마크업과 따로 확인할 수 없으므로 형식이 바뀐 페이지도 범용 추출로 대신하지 않는다(parse_failed로 남김). 범용 추출은 기존
    파서가 없는 원문에만 쓴다.
    """
    kind = page_kind(url)
    if kind == "event-api":
        return (kind, *_event_api(raw, title, list(event_rows)))
    if kind == "event-detail":
        return kind, _event_detail(raw, url), None
    if kind == WELFARE_HOST:
        return "welfare-api", _welfare_detail(raw, url), None
    if kind == ASMEDIA_KIND:
        return kind, _asmedia_course(raw, title, list(dates), [list(link) for link in links]), None
    text, _ = decode_input(raw, "원문 페이지")
    strict = _strict_parser(kind, {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()})
    if strict is None:
        return "generic", generic_media(text, url), None
    return kind, [{key: item[key] for key in ("kind", "source_url", "label", "url_source") if key in item}
                  for item in strict(text)], None



# --- 주소·연결 안전 ---

class RejectedURL(ValueError):
    """Python과 브라우저의 해석이 갈릴 수 있는 표기이거나 허용 밖 호스트인 주소."""


class RejectedHost(ValueError):
    """연결 목적지가 공인 IP가 아니거나, 브라우저 응답의 주소가 요청과 다름."""


class BrowserError(ValueError):
    """브라우저·드라이버·DevTools 연결의 일시 오류. 보완 단계에서 횟수 한도 안에 다시 시도한다."""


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


def transfer_seconds(limit: int) -> float:
    """한 번의 전송 전체(연결·머리·본문)에 주는 시간. 한도에 비례한다(8MiB 약 114초, 50MiB 약 554초)."""
    return 30 + limit / 100_000


def fetch_url(url: str, received: dict, limit: int) -> bytes:
    parts = urlsplit(checked_url(url, ROBOTS_HOSTS | {urlsplit(API_URL).hostname}))
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    return _fetch("GET", path, None, limit, host=parts.hostname, source=parts.hostname, received=received,
                  max_bytes=LARGE_MAX_BYTES, connection_class=PinnedHTTPSConnection,
                  deadline=time.monotonic() + transfer_seconds(limit))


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

def main_private_root() -> Path:
    """같은 저장소 본 작업 트리의 data/private 하나. worktree에서도 Git 공용 디렉터리(본 저장소 .git)의 부모 쪽이다."""
    try:
        common = subprocess.run(
            ["git", "-C", str(Path(__file__).resolve().parent), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        common = ""
    if not common:
        raise ValueError("Git 저장소를 확인할 수 없어 data/private 위치를 정할 수 없습니다.")
    return Path(common).parent / "data" / "private"


class OutputDir:
    """같은 저장소 본 작업 트리의 data/private 바로 아래 출력 폴더. 하위 폴더·파일은 디렉터리 fd와 O_NOFOLLOW로만 연다.

    쓰기는 임시 파일에 끝까지 쓰고 fsync한 뒤 바꿔 넣으므로(디렉터리도 fsync) 읽는 쪽에는 반쯤 쓴 파일이 보이지 않는다.
    쓰기용으로 열면 폴더 fd에 비차단 flock을 걸어 닫을 때까지 다른 실행을 막는다(잠금 파일 없음, 프로세스가 끝나면 풀림).
    하위 폴더(files·pages·robots)는 처음 쓸 때 만든다. 형식을 확인하고 거부하는 실행은 아무것도 만들지 않는다.
    write=False(report)는 아무것도 만들거나 잠그지 않고 있는 폴더만 연다. create=False(complete)는 없는 폴더를 만들지 않는다.
    """

    _DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def __init__(self, out: Path, root: Path | None = None, *, write: bool = True, create: bool = True):
        """root는 시험만 바꾼다. 실행에서는 main_private_root() 하나만 승인한다."""
        root = Path(os.path.abspath(main_private_root() if root is None else root))
        out = Path(os.path.abspath(out))
        if (root.parts[-2:] != ("data", "private") or out.parent != root
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", out.name) is None):
            raise ValueError(f"출력 폴더는 같은 저장소 본 작업 트리의 data/private 바로 아래 이름이어야 합니다({root}).")
        self.path = out
        self.fds: dict[str | None, int] = {}
        try:
            root_fd = os.open(root, self._DIRECTORY)
        except OSError:
            raise ValueError("data/private 루트를 열 수 없습니다(심볼릭 링크 불가).") from None
        try:
            if root.resolve() != root or not os.path.samestat(os.fstat(root_fd), os.lstat(root)):
                raise ValueError("data/private 루트가 확인 중에 바뀌었거나 심볼릭 링크를 거칩니다.")
            private_stat(root_fd)
            self.fds[None] = self._directory(root_fd, out.name, create=write and create)
            if write:
                try:
                    fcntl.flock(self.fds[None], fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise ValueError("다른 실행이 이 출력 폴더를 쓰고 있습니다.") from None
        except BaseException:
            self.close()
            raise
        finally:
            os.close(root_fd)

    def _directory(self, parent: int, name: str, create: bool = True) -> int:
        if create:
            try:
                os.mkdir(name, mode=0o700, dir_fd=parent)
            except FileExistsError:
                pass
        try:
            descriptor = os.open(name, self._DIRECTORY, dir_fd=parent)
        except OSError:
            raise ValueError(f"출력 폴더 {name}을 안전하게 열 수 없습니다(없거나 심볼릭 링크).") from None
        private_stat(descriptor)
        return descriptor

    def _sub(self, sub: str | None, create: bool) -> int | None:
        """하위 폴더 fd. create가 아니면 없는 하위 폴더를 만들지 않고 None을 돌려준다."""
        if sub not in self.fds:
            if not create:
                try:
                    os.stat(sub, dir_fd=self.fds[None], follow_symlinks=False)
                except FileNotFoundError:
                    return None
            self.fds[sub] = self._directory(self.fds[None], sub, create=create)
        return self.fds[sub]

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

    def exists(self, sub: str | None, name: str) -> bool:
        directory = self._sub(sub, create=False)
        try:
            if directory is None:
                return False
            os.stat(self._name(name), dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return False
        return True

    def read(self, sub: str | None, name: str, limit: int) -> bytes | None:
        directory = self._sub(sub, create=False)
        if directory is None:
            return None
        try:
            descriptor = os.open(self._name(name), os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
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
        directory, name = self._sub(sub, create=True), self._name(name)
        temporary = f".{name}.{os.getpid()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)  # 바꿔 넣은 이름도 강제 종료·전원 차단 뒤에 남게 한다.
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=directory)
            except FileNotFoundError:
                pass
            raise

    def store(self, name: str, data: bytes) -> bool:
        """해시 이름 파일에 data를 둔다. 같은 바이트일 때만 기존 파일을 공유한다.

        확인된 손상(내용의 SHA-256이 data와 다름: 중단된 쓰기·더 큰 파일)과 심볼릭 링크는 같은 이름으로 바로잡는다.
        해시는 맞는데 바이트가 다르거나(해시 충돌) 대조할 수 없으면(일반 파일 아님·읽기 오류) 기존 파일을 두고 False.
        """
        try:
            descriptor = os.open(self._name(name), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=self._sub("files", create=True))
        except FileNotFoundError:
            self.write("files", name, data)
            return True
        except OSError as error:
            if error.errno != errno.ELOOP:
                return False
            self.write("files", name, data)  # 심볼릭 링크 자체를 바꾼다(가리키는 곳은 건드리지 않음).
            return True
        try:
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    return False
                if _file_digest(stream) != hashlib.sha256(data).hexdigest():
                    damaged = True
                else:
                    stream.seek(0)
                    damaged = False
                    if stream.read(len(data) + 1) != data:
                        return False  # 해시 충돌: 기존 파일을 보존한다.
        except OSError:
            return False
        if damaged:
            self.write("files", name, data)
        return True


def _file_digest(stream) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _write_jsonl(out: OutputDir, name: str, rows: list[dict]) -> None:
    out.write(None, name, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8"))


def _read_jsonl(out: OutputDir, name: str) -> list[dict]:
    raw = out.read(None, name, 1024 * 1024 * 1024)
    # splitlines()는 U+2028 같은 유니코드 줄 구분자에서도 끊으므로 \n으로만 나눈다.
    return [json.loads(line) for line in (raw or b"").decode("utf-8").split("\n") if line]


def read_manifest(out: OutputDir) -> list[dict]:
    return _read_jsonl(out, "manifest.jsonl")


def write_manifest(out: OutputDir, rows: list[dict]) -> None:
    """manifest 전체를 한 번에 바꿔 넣는다. 강제 종료돼도 이전 판이나 새 판 가운데 하나만 남는다."""
    _write_jsonl(out, "manifest.jsonl", rows)


def _group(row: dict) -> tuple:
    """공지·문서 버전·원문 주소 묶음. 한 묶음의 줄은 함께 확정되고, 확정된 묶음은 다시 받거나 고치지 않는다."""
    return row.get("event_id"), row.get("document_version_id"), row["official_url"]


# --- robots·개인정보 표시 ---

def _robots(fetch, host: str, out: OutputDir, sleep) -> dict | None:
    """robots.py와 같은 기준이다. 원문을 받지 못하면(HTTP 200 밖·연결 실패·시간 초과) None으로 규칙 없이 진행하고
    (2026-11-29 사용자 결정), HTTP 200인데 읽거나 해석하지 못하면 멈춘다."""
    try:
        raw = _request(fetch, f"https://{host}/robots.txt", {}, sleep, robots.MAX_BYTES)
    except ValueError as error:
        if not isinstance(error, SourceHTTPError) and not str(error).endswith(robots._FETCH_ERRORS):
            raise ValueError(f"{host} robots.txt를 확인할 수 없어 멈춥니다: {error}") from None
        raw = b""  # 마지막 조회가 실패했음을 남긴다(보관 규칙을 읽는 단계가 unavailable로 판정).
    out.write("robots", f"{host}.txt", raw)
    return robots.robots_rules(raw) if robots.robots_text(raw) else None


def _saved_robots(out: OutputDir, host: str) -> dict | None:
    """마지막 조회 결과. 받지 못했으면 빈 파일이 남아 있어 None(unavailable)이다."""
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


def flagged(row: dict) -> bool:
    """저장된 표시와 지금 기준의 재판정 가운데 하나라도 참이면 개인정보 의심으로 다룬다."""
    return bool(row.get("personal_data_suspected")) or personal_data_suspected(row)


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
                            "json_unchecked": "JSON처럼 시작하지만 1MiB를 넘거나 너무 깊어 확인하지 못했습니다(보완 대상).",
                            "empty": "빈 응답입니다."}[fmt]
        return result
    relative = f"{result['sha256']}.{fmt}"
    if not out.store(relative, raw):  # 같은 SHA-256 이름은 같은 바이트일 때만 공유한다.
        result["reason"] = "같은 해시 이름에 다른 내용의 파일이 있어 저장하지 않았습니다(기존 파일 보존)."
        return result
    result.update(status=status, file=f"files/{relative}")
    return result


def _download(fetch, url: str, out: OutputDir, sleep, limit: int = MAX_BYTES, interval: float = INTERVAL,
              hosts: frozenset[str] = FILE_HOSTS) -> dict:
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
    result["final_url"] = checked_url(url, hosts)  # 리디렉션을 따르지 않으므로 요청 주소가 최종 주소다.
    return _store(out, raw, result)


def _browser_fetch(call, method: str, out: OutputDir, sleep, limit: int, expected: str,
                   interval: float = BROWSER_INTERVAL) -> dict:
    """브라우저로 받은 파일도 간격·한도·해시·형식 판정을 HTTP와 같게 한다. 응답 주소가 요청 주소와 다르면 저장하지 않는다.

    expected는 checked_url로 다시 조립한 요청 주소다.
    """
    result = _result(method, limit)
    sleep(interval)
    try:
        got = call(limit)
    except BrowserError:
        raise  # 세션·드라이버 오류는 보완 단계가 세션을 버리고 센다.
    except ValueError as error:
        if isinstance(error, (RejectedHost, RejectedURL)):
            result["status"] = "rejected_host" if isinstance(error, RejectedHost) else "rejected_url"
        elif str(error).endswith("허용 크기를 초과했습니다."):
            result["status"] = "too_large"
        result.update(reason=str(error), retryable=_transient(error))
        return result
    final = got.get("final_url")
    try:
        verified = checked_url(final, FILE_HOSTS)
    except RejectedURL:
        verified = None
    if verified is None or verified != final or final != expected:
        result.update(status="rejected_host", reason="응답 주소가 요청 주소와 다르거나 허용 밖입니다.")
        return result
    result.update(final_url=final,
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
    return fields


# --- 수집 ---

# 글 속 주소는 ASCII 인쇄 글자까지만 읽는다(주소 뒤에 붙은 한글·`】` 같은 괄호는 주소가 아니다). 역슬래시는 주소에
# 넣어 읽어 `checked_url`이 통째로 버리게 한다(앞부분만 잘라 다른 번호의 글로 읽지 않는다).
_TEXT_URL = re.compile(r"https?://(?:(?![\"'<>()\[\]])[\x21-\x7e])+", re.ASCII | re.I)
_LINKED_KINDS = frozenset(_KINDS.values()) - {"event-api"}  # 첨부를 읽을 줄 아는 안성시 게시판
_LINKED_LIMIT = 8  # 공지 하나가 끌어오는 게시글 수. 2026-12-05 공개본 698건의 최대는 5개였다.
# 묶음을 고르는 규칙의 번호. 1: 원문·--extra-url, 2: 공지 글이 가리킨 게시글(linked) 추가,
# 3: 미디어센터를 적은 공지의 강좌 포스터(asmedia) 추가.
_ENTRY_RULES = 3


# 파서가 게시글을 가리는 인자. 여기 없는 종류(범용 추출)는 인자 전체로 가린다.
_POST_ID = {"gosi": "notAncmtMgtNo", "library": "bIdx", "edu-course": "eduLctreNo", "event-detail": "idx",
            **{board: "bIdx" for board in BOARDS}}
_POST_NUMBER = re.compile(r"[1-9][0-9]{0,17}")  # 고시·게시판 파서가 받는 번호 형식


def _post(url: object) -> tuple[str, str, tuple] | None:
    """받을 수 있는 공식 주소면 (다시 조립한 주소, 종류, 게시글 키), 아니면 None.

    키는 파서(`page_media`)가 읽는 대로 정한다. 같은 인자가 여러 번이면 첫 값을 보고, 게시글 번호 인자가 정해진
    종류는 그 번호만 본다(`mId`만 다른 주소는 같은 글). 그 번호가 없거나 숫자가 아니면 게시글 주소가 아니다.
    """
    try:
        url = checked_url(url, PAGE_HOSTS)
    except ValueError:
        return None
    parts, kind = urlsplit(url), page_kind(url)
    query = {key: values[0] for key, values in parse_qs(parts.query).items()}
    if kind not in _POST_ID:
        return url, kind, (parts.hostname, parts.path, tuple(sorted(query.items())))
    number = query.get(_POST_ID[kind], "")
    return (url, kind, (parts.hostname, parts.path, number)) if _POST_NUMBER.fullmatch(number) else None


def _linked_urls(notice: dict, own: set[tuple]) -> list[str]:
    """공지 글(신청 방법·근거 인용 등)이 가리키는 다른 안성시 게시글 주소. 나온 순서, 같은 게시글은 한 번.

    공고문·신청서가 원문이 아니라 가리킨 게시글에만 붙은 공지가 있다(예: 고시 75185, 도서관 공지 197323).
    첨부를 읽을 줄 아는 게시판(`_KINDS`)만 따라가고 자기 원문은 뺀다. 글 속의 깨진 주소·읽을 수 없는 글자가 든
    주소는 robots 판정과 요청에 닿기 전에 버린다.
    """
    found: dict[tuple, str] = {}

    for value in _texts(notice):
        for url in _TEXT_URL.findall(value):
            while "&amp;" in url:  # 인용 글에는 `&amp;amp;`처럼 두 번 인코딩된 주소도 있다.
                url = url.replace("&amp;", "&")
            post = _post(url.rstrip(".,"))  # 조각(#…)은 `checked_url`이 검사한 뒤에 뗀다.
            if post and post[1] in _LINKED_KINDS and post[2] not in own:
                found.setdefault(post[2], post[0])
    return list(found.values())


def _entry_rules(snapshot: object) -> int:
    """폴더를 시작한 묶음 규칙의 번호. 번호가 없는 스냅숏은 원문·--extra-url만 고르던 판(1)이 만들었다.

    이 판이 모르는 번호의 폴더에는 collect·complete 모두 쓰기 전에 멈춘다.
    """
    rules = snapshot.get("entry_rules", 1) if isinstance(snapshot, dict) else None
    if type(rules) is not int or not 1 <= rules <= _ENTRY_RULES:
        raise ValueError("이 판이 모르는 묶음 규칙으로 시작한 폴더입니다. 그 판으로 이어 받거나 새 폴더를 쓰세요.")
    return rules


def _sources(document: dict, extra_urls: list[str], *, linked: bool,
             asmedia: bool = False) -> tuple[list[dict], int]:
    """받을 묶음과, 공지당 상한(`_LINKED_LIMIT`)을 넘어 고르지 않은 가리킨 게시글 수."""
    data = document["data"]
    by_version = {source["document_version_id"]: source for source in data["sources"]}
    entries, over_limit = [], 0
    for notice in data["notices"]:
        for version in notice["source_version_ids"]:
            source = by_version[version]
            entries.append({"origin": "public", "event_id": notice["event_id"], "notice_title": notice["title"],
                            "document_version_id": version, "document_id": source["document_id"],
                            "source_title": source.get("title"), "official_url": source["official_url"]})
        mentioned, links = _asmedia_refs(notice) if asmedia else (False, [])
        if mentioned:  # 신청 방법 등에 적힌 누리집
            occurrences = notice.get("occurrences")
            entries.append({"origin": "asmedia", "event_id": notice["event_id"], "notice_title": notice["title"],
                            "document_version_id": None, "document_id": None, "source_title": None,
                            "official_url": ASMEDIA_CATALOG_URL, "notice_dates": notice_dates(
                                occurrences.get("value") if isinstance(occurrences, dict) else None),
                            "asmedia_links": links})
        if not linked:
            continue
        # 받을 수 없는 원문(외부 호스트·포트·http)은 같은 글의 공식 주소를 막지 않는다.
        urls = _linked_urls(notice, {post[2] for version in notice["source_version_ids"]
                                     if (post := _post(by_version[version]["official_url"]))})
        over_limit += max(0, len(urls) - _LINKED_LIMIT)
        entries += [{"origin": "linked", "event_id": notice["event_id"], "notice_title": notice["title"],
                     "document_version_id": None, "document_id": None, "source_title": None, "official_url": url}
                    for url in urls[:_LINKED_LIMIT]]
    entries += [{"origin": "extra", "event_id": None, "notice_title": None, "document_version_id": None,
                 "document_id": None, "source_title": None, "official_url": url} for url in extra_urls]
    return entries, over_limit


def _bounded(path: Path) -> bytes:
    """보관 원본은 원문과 같은 상한까지만 읽는다(상한+1바이트를 읽어 초과를 안다)."""
    with path.open("rb") as stream:
        return stream.read(MAX_BYTES + 1)


def _read_archive(directory: Path | None, pattern: str) -> dict[str, bytes] | None:
    """보관 묶음 파일을 이름순으로 한 번만, 원문 상한+1바이트까지 읽는다. 제목 대조·스냅숏 해시·원문 복사에 이 바이트를
    함께 쓰므로 읽는 사이에 파일이 바뀌어도 서로 어긋나지 않는다(상한을 넘은 파일은 넘은 상태로 고정된다)."""
    if directory is None:
        return None
    files, total = {}, 0
    for path in sorted(directory.glob(pattern)):
        files[path.name] = _bounded(path)
        total += len(files[path.name])
        # 묶음 전체를 메모리에 두므로 파일별 상한과 별도로 총량에도 한도를 둔다. 넘으면 쓰기 전에 멈춘다.
        if total > ARCHIVE_TOTAL_BYTES:
            raise ValueError(f"보관 묶음 {directory.name}이 허용 총량을 초과했습니다.")
    return files


def _event_archive(files: dict[str, bytes]) -> tuple[dict[str, bytes], list[dict]]:
    """행사 보관 쪽(page-N.json)과 제목 대조에 쓰는 전체 행. 모든 쪽을 대조에 쓰므로 상한을 넘거나 성공 응답·목록
    형식이 아닌 쪽이 있으면 쓰기 전에 멈춘다."""
    pages = {name: raw for name, raw in files.items() if re.fullmatch(r"page-[1-9][0-9]*\.json", name)}
    rows = []
    for name, raw in pages.items():
        if len(raw) > MAX_BYTES:
            raise ValueError(f"행사 보관 쪽 {name}이 허용 크기를 초과했습니다.")
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("success") is not True or not isinstance(data.get("list"), list):
            raise ValueError(f"행사 보관 쪽 {name}이 성공 응답이 아니거나 목록 형식이 아닙니다.")
        rows += data["list"]
    return pages, rows


def _archive_digest(files: dict[str, bytes] | None) -> str | None:
    """보관 묶음의 파일 이름·내용(상한+1바이트까지 읽은 바이트) 해시. 첫 실행에 고정하고 이어 받을 때 대조한다."""
    if files is None:
        return None
    digest = hashlib.sha256()
    for name, raw in files.items():
        digest.update(name.encode("utf-8") + b"\0" + hashlib.sha256(raw).digest())
    return digest.hexdigest()


def _archived_source(kind: str, url: str, archives: dict) -> tuple[Path, bytes]:
    """apiKey가 필요하거나 스크립트로 그려지는 원문은 공개본을 만든 보관 원본(행사 API 쪽·복지 API 상세)을 쓴다.

    archives는 {종류: (보관 폴더, 읽어 둔 파일 바이트)}다. 찾을 수 없으면 사유를 담은 ValueError.
    """
    directory, files = archives[kind]
    query = parse_qs(urlsplit(url).query)
    if kind == "event-api":
        number = query.get("currentPage", [""])[0]
        if re.fullmatch(r"[1-9][0-9]{0,5}", number) is None:  # ASCII 십진수만(`²`도 isdigit()은 통과한다)
            raise ValueError("행사 원문 주소의 쪽 번호가 올바르지 않습니다.")
        name = f"page-{number}.json"
    else:
        service = query.get("wlfareInfoId", [""])[0]
        name = f"detail-{service}.xml" if re.fullmatch(r"WLF[0-9]{8}", service) else None
    if files is None or name not in files:
        raise ValueError("보관 원본이 없습니다.")
    return directory / name, files[name]


def _board(url: str) -> str | None:
    try:
        return page_kind(url)
    except ValueError:  # 해석할 수 없는 주소(`https://[` 등)
        return None


def _page_stem(url: str) -> str:
    """원문 주소마다 하나뿐인 파일 이름(주소의 SHA-256). 주소와 처음 받은 바이트가 이 파일 하나로 함께 확정된다."""
    return hashlib.sha256(url.encode("utf-8", "surrogatepass")).hexdigest()


def _keep_page(out: OutputDir, page: dict, raw: bytes) -> dict:
    """원문 바이트를 pages/<주소 SHA-256>에 고정한다. 주소마다 한 번만 쓰고, 이어 받는 실행도 이 바이트를 쓴다."""
    array = page["board"] == ASMEDIA_KIND and raw[:1] == b"["  # 미디어센터 강좌 목록(최상위 배열)
    extension = "json" if raw[:1] == b"{" or array else "xml" if raw[:5] == b"<?xml" else "html"
    page["sha256"] = hashlib.sha256(raw).hexdigest()
    page["file"] = f"pages/{_page_stem(page['official_url'])}.{extension}"
    out.write("pages", page["file"].removeprefix("pages/"), raw)
    return {**page, "raw": raw}


def _stored_page(out: OutputDir, url: str, archives: dict) -> dict | None:
    """색인(pages.jsonl)에 적기 전에 멈춰 남은 그 주소의 원문 바이트가 있으면 기록을 되살린다(보관 원본이면 그 경로도)."""
    for extension in ("html", "json", "xml"):
        name = f"{_page_stem(url)}.{extension}"
        raw = out.read("pages", name, MAX_BYTES)
        if raw is not None:
            board = _board(url)
            record = {"official_url": url, "board": board, "reason": None, "file": f"pages/{name}",
                      "status": "archived" if board in archives else "fetched",
                      "sha256": hashlib.sha256(raw).hexdigest(), "fetched_at": None}
            if board in archives:
                record["archive"] = str(_archived_source(board, url, archives)[0])
            return record
    return None


def _fixed_page(out: OutputDir, record: dict) -> dict:
    """이 폴더에서 처음 받은 원문 기록을 그대로 쓴다(요청 없음). 바이트가 없거나 해시가 다르면 멈춘다."""
    if not record.get("file"):
        return record  # 처음에 받지 못한 원문(page_failed·page_skipped_*)은 같은 결과로 둔다.
    raw = out.read("pages", str(record["file"]).removeprefix("pages/"), MAX_BYTES)
    if raw is None or hashlib.sha256(raw).hexdigest() != record.get("sha256"):
        raise ValueError(f"고정한 원문 {record['file']}이 없거나 기록과 다릅니다. 새 폴더를 쓰세요.")
    return {**record, "raw": raw}


def _page(url: str, out: OutputDir, rules: dict, fetch, sleep, archives: dict, log) -> dict:
    page = {"official_url": url, "board": _board(url), "status": None, "reason": None, "file": None, "sha256": None,
            "fetched_at": None}
    if page["board"] == ASMEDIA_KIND and ASMEDIA_HOST not in rules:
        page["board"] = ASMEDIA_HOST  # 센터 robots를 읽지 않은 규칙 1·2 폴더는 강좌 목록을 종전처럼 외부 원문으로 본다.
    try:
        host = urlsplit(url).hostname
    except ValueError:
        return {**page, "status": "page_failed", "reason": "원문 주소를 해석할 수 없습니다."}
    kind = page["board"]
    if kind in archives:
        try:
            path, raw = _archived_source(kind, url, archives)
        except ValueError as error:
            return {**page, "status": "page_failed", "reason": str(error)}
        if len(raw) > MAX_BYTES:
            return {**page, "status": "page_failed", "reason": "보관 원본이 허용 크기를 초과했습니다."}
        return _keep_page(out, {**page, "status": "archived", "archive": str(path)}, raw)
    if host not in PAGE_HOSTS and kind != ASMEDIA_KIND:
        return {**page, "status": "page_skipped_host"}
    if robots_verdict(rules, url) == "disallowed":
        return {**page, "status": "page_skipped_robots"}
    page["fetched_at"] = _now()
    try:
        raw = _request(fetch, url, {}, sleep, MAX_BYTES, host_interval(rules, url, INTERVAL))
    except ValueError as error:
        return {**page, "status": "page_failed", "reason": str(error)}
    log(f"원문: {kind} fetched")
    return _keep_page(out, {**page, "status": "fetched"}, raw)


def _parse_entry(entry: dict, page: dict, event_rows: list[dict]) -> dict:
    result = {"parser": None, "parser_error": None, "items": [], "error": None}
    if "raw" in page:
        try:
            asmedia = entry["origin"] == "asmedia"  # 강좌는 공지 제목·일정으로 고른다.
            result["parser"], result["items"], result["parser_error"] = page_media(
                entry["official_url"], page["raw"], title=entry["notice_title" if asmedia else "source_title"],
                event_rows=event_rows, dates=entry.get("notice_dates", ()), links=entry.get("asmedia_links", ()))
        except Exception as error:  # 한 원문의 해석·신원 확인 실패가 나머지 수집을 멈추지 않게 사유만 남긴다.
            result["error"] = f"{type(error).__name__}: {error}"
    return result


def _fetch_items(items: list[dict], downloads: dict[str, dict], rules: dict, fetch, out: OutputDir, sleep,
                 log, hosts: frozenset[str] = FILE_HOSTS) -> None:
    """본문 이미지도 같은 규칙으로 받는다. robots가 막은 주소는 `complete` 단계로 넘긴다."""
    for item in items:
        url = item["source_url"]
        if url is None or url in downloads:
            continue
        try:
            if urlsplit(url).hostname not in hosts:
                downloads[url] = {"status": "skipped_host"}
                continue
            checked_url(url, hosts)
            if robots_verdict(rules, url) == "disallowed":
                downloads[url] = {"status": "skipped_robots"}
                continue
            downloads[url] = _download(fetch, url, out, sleep, MAX_BYTES, host_interval(rules, url, INTERVAL), hosts)
        except RejectedURL as error:
            downloads[url] = {"status": "rejected_url", "reason": str(error)}
        except Exception as error:  # 항목 하나의 오류(주소 해석·저장 등)가 나머지 수집을 멈추지 않게 한다.
            downloads[url] = {**_result("http", MAX_BYTES), "reason": f"{type(error).__name__}: {error}",
                              "retryable": True}
        log(f"첨부 {len(downloads)}: {downloads[url]['status']} {downloads[url].get('format_by_header')}")


def _entry_rows(entry: dict, page: dict, result: dict, downloads: dict[str, dict], rules: dict) -> list[dict]:
    base = {**entry, "board": page["board"], "page_status": page["status"], "page_file": page["file"],
            "parser": result["parser"], "parser_error": result["parser_error"]}
    if not result["items"]:
        if page["status"] not in ("fetched", "archived"):
            status = page["status"]
        elif result["error"]:
            status = "parse_failed"  # 다른 게시물·없는 게시물·형식 변경. 첨부 0건과 구분한다.
        else:
            status = "no_candidates" if result["parser"] == "generic" else "no_attachments"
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
        if item.get("url_source"):
            row["url_source"] = item["url_source"]
        rows.append({**row, "personal_data_suspected": personal_data_suspected(row)})
    return rows


def collect(out: OutputDir, fetch_document, *, event_archive: Path, welfare_archive: Path | None = None,
            extra_urls: list[str] = (), fetch=fetch_url, sleep=time.sleep, log=lambda message: None) -> dict:
    """출력 폴더 하나는 수집 한 번의 스냅숏이다.

    - 첫 실행은 공개 공지 목록(fetch_document())·`--extra-url`·보관 묶음의 절대 경로와 내용 해시·robots.txt 판정을
      폴더에 고정한다(notices.json·snapshot.json·robots/). 공지가 0개인 첫 실행도 0줄 manifest로 끝낸다.
    - 묶음(공지·문서 버전·원문 주소) 하나를 끝낼 때마다 그 묶음의 줄을 manifest에 한 번에 확정한다. 확정된 줄은 다시
      받거나 고치지 않는다. 중간에 멈추면 같은 명령으로 확정되지 않은 묶음만 처음부터 다시 받는다.
    - 원문은 주소마다 처음 받은 바이트(pages/<주소 SHA-256>)를 이어 받는 실행도 그대로 쓴다. 색인(pages.jsonl)을 쓰기
      전에 멈췄으면 그 파일에서 기록을 되살린다.
    - 모든 묶음이 끝난 폴더, 다른 설정으로 시작한 폴더, 옛 형식 폴더에는 아무것도 쓰지 않고 멈춘다. 공지 목록이나
      첨부가 바뀐 뒤 다시 받으려면 새 폴더를 쓴다.
    """
    event_archive = Path(os.path.abspath(event_archive))
    welfare_archive = Path(os.path.abspath(welfare_archive)) if welfare_archive else None
    event_files = _read_archive(event_archive, "page-*.json")
    welfare_files = _read_archive(welfare_archive, "detail-*.xml")
    event_pages, event_rows = _event_archive(event_files)  # 읽을 수 없는 쪽이 있으면 쓰기 전에 멈춘다.
    archives = {"event-api": (event_archive, event_pages), WELFARE_HOST: (welfare_archive, welfare_files)}
    settings = {"extra_urls": list(extra_urls), "event_archive": str(event_archive),
                "event_archive_sha256": _archive_digest(event_files),
                "welfare_archive": str(welfare_archive) if welfare_archive else None,
                "welfare_archive_sha256": _archive_digest(welfare_files)}
    started = _now()
    snapshot = out.read(None, "snapshot.json", 1024 * 1024)
    if snapshot is None:
        if out.exists(None, "manifest.jsonl") or out.exists(None, "pages.jsonl"):
            raise ValueError("옛 형식(다시 받아 병합하던) 폴더입니다. 새 폴더를 쓰세요.")
        document_raw = fetch_document()
        rules = {host: _robots(fetch, host, out, sleep) for host in sorted(_robot_hosts(_ENTRY_RULES))}
        out.write(None, "notices.json", document_raw)
        entry_rules = _ENTRY_RULES
        out.write(None, "snapshot.json", json.dumps({**settings, "entry_rules": entry_rules, "created_at": started},
                                                    ensure_ascii=False).encode())
    else:
        fixed = json.loads(snapshot)
        if "event_archive_sha256" not in fixed:  # develop 0063e69가 만든 스냅숏(보관 묶음 해시 없음). 이행하지 않는다.
            raise ValueError("이전 형식의 스냅숏이라 이어 받을 수 없습니다. 새 폴더로 다시 수집하세요.")
        if {key: fixed.get(key) for key in settings} != settings:
            raise ValueError("이 폴더는 다른 --extra-url·보관 묶음(경로·내용)으로 시작했습니다. 같은 설정으로 이어 받거나 "
                             "새 폴더를 쓰세요.")
        document_raw = out.read(None, "notices.json", 64 * 1024 * 1024)
        if document_raw is None:
            raise ValueError("고정한 notices.json이 없습니다. 새 폴더를 쓰세요.")
        entry_rules = _entry_rules(fixed)
        rules = {host: _saved_robots(out, host) for host in sorted(_robot_hosts(entry_rules))}
    document = json.loads(document_raw)
    # 묶음은 폴더를 시작한 규칙으로 고른다. 규칙이 늘어도 끝난 폴더가 다시 열리거나 줄이 늘지 않는다.
    entries, over_limit = _sources(document, settings["extra_urls"], linked=entry_rules >= 2, asmedia=entry_rules >= 3)
    if over_limit:
        log(f"공지당 상한({_LINKED_LIMIT}개)을 넘은 가리킨 게시글 {over_limit}개는 받지 않습니다.")
    rows = read_manifest(out)
    done = {_group(row) for row in rows}
    pending = [entry for entry in entries if _group(entry) not in done]
    if not pending and snapshot is not None and out.exists(None, "manifest.jsonl"):
        raise ValueError("이미 끝난 폴더입니다. 다시 받으려면 새 폴더를 쓰세요.")
    page_records: dict[str, dict] = {}
    for record in _read_jsonl(out, "pages.jsonl"):
        page_records.setdefault(record["official_url"], record)
    pages: dict[str, dict] = {}
    downloads: dict[str, dict] = {}  # 같은 실행에서 실제로 받은 응답만 주소별로 공유한다.
    poster_downloads: dict[str, dict] = {}  # 허용 호스트가 다른 미디어센터 포스터 줄끼리만 공유한다.
    for entry in pending:
        if _group(entry) in done:
            continue
        url = entry["official_url"]
        if url not in pages:
            record = page_records.get(url) or _stored_page(out, url, archives)
            pages[url] = _fixed_page(out, record) if record else _page(url, out, rules, fetch, sleep, archives, log)
            if url not in page_records:  # 주소마다 첫 기록만 덧붙인다.
                page_records[url] = {key: value for key, value in pages[url].items() if key != "raw"}
                _write_jsonl(out, "pages.jsonl", list(page_records.values()))
        result = _parse_entry(entry, pages[url], event_rows)
        cache = poster_downloads if entry["origin"] == "asmedia" else downloads
        _fetch_items(result["items"], cache, rules, fetch, out, sleep, log, _file_hosts(entry["origin"]))
        rows.extend(_entry_rows(entry, pages[url], result, cache, rules))
        write_manifest(out, rows)  # 이 묶음의 줄을 한 번에 확정한다.
        done.add(_group(entry))
    if not out.exists(None, "manifest.jsonl"):
        write_manifest(out, rows)  # 묶음이 하나도 없던 첫 실행도 0줄 manifest로 끝낸다.
    # 실행 요약은 표준 출력으로만 낸다(폴더에 쓰면 마지막 확정 직후 멈춘 실행에서 빠질 수 있다). report가 manifest로 다시 센다.
    return {"started_at": started, "finished_at": _now(), "notices": len(document["data"]["notices"]),
            "entries": len(entries), "linked_over_limit": over_limit, "processed_groups": len(pending),
            "pages": len(page_records), "rows": len(rows),
            "requested_attachment_urls": len(downloads.keys() | poster_downloads.keys()),
            "status": dict(Counter(row["status"] for row in rows)),
            "settings": {"interval_seconds": INTERVAL, "retries": RETRIES, "max_bytes": MAX_BYTES,
                         "page_hosts": sorted(PAGE_HOSTS), "file_hosts": sorted(FILE_HOSTS), **settings}}


# --- 보완 수집(브라우저·큰 파일) ---

def _request_url(url: object) -> str | None:
    """실제로 요청되는 주소(`checked_url`이 다시 조립한 값, 조각 없음). 검사에 걸리는 주소는 None이다."""
    try:
        return checked_url(url, FILE_HOSTS)
    except RejectedURL:
        return None


def _plan(row: dict) -> tuple[str, int] | None:
    """받지 못한 항목을 받을 방법과 크기 한도. 받을 방법이 없으면 None. 저장한 줄은 다시 받지 않는다.

    방법은 매번 지금의 robots 판정으로 정한다. robots가 막은 주소는 브라우저, 그 밖은 원래 방법을 쓴다.
    미디어센터 포스터는 HTTP로만 다시 받는다(브라우저 준비가 센터 이름 해석에 기대지 않게).
    """
    plan = _method(row)
    return None if plan and row.get("origin") == "asmedia" and plan[0] != "http" else plan


def _method(row: dict) -> tuple[str, int] | None:
    url = row.get("source_url")
    if row.get("attachment_index") is None or not url or row["status"] in SAVED:
        return None
    try:
        if urlsplit(url).hostname not in _file_hosts(row.get("origin")):
            return None
    except ValueError:
        return None
    status, method, limit = row["status"], row.get("fetch_method"), row.get("size_limit") or MAX_BYTES
    preferred = "browser" if row.get("robots") == "disallowed" else None
    if status in ("skipped_image", "skipped_robots"):
        return preferred or "http", MAX_BYTES
    if status == "failed" and method == "http" and (
            row.get("reason") in ("HTTP 401", "HTTP 403") or row.get("format_by_header") in FAILED_FORMATS):
        return "browser", MAX_BYTES  # 세션·스크립트가 필요한 것으로 보이는 응답
    if status == "failed" and row.get("retryable") and row.get("attempts", 1) < MAX_ATTEMPTS:
        return preferred or method or "http", limit  # 연결·5xx·브라우저 일시 오류
    if status == "too_large" and limit < LARGE_MAX_BYTES:
        return preferred or method or "http", LARGE_MAX_BYTES
    return None


def complete(out: OutputDir, *, browser_factory, fetch=fetch_url, sleep=time.sleep, log=lambda message: None) -> dict:
    """collect 결과에서 저장되지 않은 첨부 줄만 채운다. 저장한 줄(saved·saved_unverified)은 어떤 필드도 바꾸지 않는다.

    robots 차단·401·403·오류 응답은 브라우저, 8MiB 초과는 같은 방법으로 50MiB까지 다시 받는다. 한 항목이 차례로 여러
    단계를 거칠 수 있다(예: 브라우저 → 큰 파일). 보완한 줄마다 manifest 전체를 한 번에 바꿔 넣는다.
    - 다운로드 한 건의 오류(서버 5xx·시간 초과 포함)는 그 줄의 일시 실패로 남기고 다음 항목으로 넘어간다.
    - 브라우저 세션·드라이버 오류는 세션을 버리고 세며, 세 번 이어지면 그 결과까지 줄에 적은 뒤 멈춘다.
    - 브라우저를 띄우지 못하면(selenium·드라이버 없음 등) 그 줄을 바꾸지 않고 멈춘다.
    """
    snapshot = out.read(None, "snapshot.json", 1024 * 1024)
    if snapshot is None:
        raise ValueError("collect로 만든 스냅숏 폴더가 아닙니다(옛 형식이거나 아직 수집 전). 새 폴더를 쓰세요.")
    entry_rules = _entry_rules(json.loads(snapshot))
    rows = read_manifest(out)
    rules = {host: _saved_robots(out, host) for host in sorted(_robot_hosts(entry_rules))}
    done: dict[tuple, dict] = {}
    # 개인정보 차단 화면을 받은 요청 주소(조각 `#…` 제외)와 그 결과(차단을 본 단계 포함).
    # 검사에 걸리는 주소(None)는 키로 두지 않는다. 그러면 주소 없는 줄·외부 줄이 None으로 이어져 덮인다.
    blocked = {key: row for row in rows
               if row.get("reason") == PERSONAL_BLOCK and (key := _request_url(row.get("source_url")))}

    def spread_blocks() -> None:
        """차단된 주소를 가리키는 저장 안 된 줄(앞서 처리한 줄 포함)에 그 결과를 옮긴다. 다시 요청하지 않는다."""
        changed = False
        for row in rows:
            seen = blocked.get(_request_url(row.get("source_url")))
            if (seen is None or row["status"] in SAVED or row.get("attachment_index") is None
                    or row.get("reason") == PERSONAL_BLOCK):
                continue
            row.update(_outcome_fields(row.get("label"), seen))
            row["personal_data_suspected"] = flagged(row)  # 저장된 표시 OR 지금 판정
            changed = True
        if changed:
            write_manifest(out, rows)

    spread_blocks()  # 지난 실행에서 차단을 본 주소(중단 뒤 재개 포함)
    stages: Counter = Counter()
    browser, browser_errors = None, 0
    try:
        for row in rows:
            if row["status"] in SAVED or row.get("attachment_index") is None:
                continue  # 저장한 줄과 원문 단위 줄은 읽기만 한다.
            row["robots"] = robots_verdict(rules, row.get("source_url"))  # 지금의 robots 판정(요청 없음)
            row["fetch_method"] = row.get("fetch_method") or ("http" if row["status"] in ("too_large", "failed") else None)
            tried: set[tuple] = set()
            for _ in range(3):  # 단계는 http → browser → 큰 파일처럼 한 방향으로만 넘어간다.
                plan = _plan(row)
                if plan is None:
                    break
                method, limit = plan
                url = row["source_url"]
                key = (method, limit, url)
                if key in tried:
                    break  # 같은 실행에서 같은 요청은 한 번만 시도한다(일시 오류는 다음 실행에서).
                tried.add(key)
                if key not in done:
                    if method != "http" and browser is None:
                        browser = browser_factory(out.path)  # 띄우지 못하면 줄을 바꾸지 않고 멈춘다.
                    try:
                        expected = checked_url(url, _file_hosts(row.get("origin")))
                        if method == "http":
                            done[key] = _download(fetch, url, out, sleep, limit, host_interval(rules, url, INTERVAL),
                                                  _file_hosts(row.get("origin")))
                        else:
                            done[key] = _browser_fetch(lambda size: browser.download(url, size), method, out, sleep,
                                                       limit, expected, host_interval(rules, url, BROWSER_INTERVAL))
                            browser_errors = 0
                    except RejectedURL as error:
                        done[key] = {**_result(method, limit), "status": "rejected_url", "reason": str(error)}
                    except BrowserError as error:  # 죽었을 수 있는 세션은 버리고 다음 항목에서 새로 띄운다.
                        done[key] = {**_result(method, limit), "reason": str(error), "retryable": True}
                        _quietly(browser.quit)
                        browser, browser_errors = None, browser_errors + 1
                    except Exception as error:  # 한 건의 오류(저장 등)는 그 줄의 일시 실패로 남긴다.
                        done[key] = {**_result(method, limit), "reason": f"{type(error).__name__}: {error}",
                                     "retryable": True}
                        if method != "http":
                            browser_errors = 0  # 브라우저는 응답했고 그 뒤(로컬 저장 등)에서 실패했다.
                    if done[key]["reason"] == PERSONAL_BLOCK:
                        blocked[_request_url(url)] = done[key]
                    stages[f"{method}{'_large' if limit == LARGE_MAX_BYTES else ''}:{done[key]['status']}"] += 1
                    log(f"보완 {len(done)}: {method} {limit} {done[key]['status']} {done[key]['format_by_header']}")
                row["attempts"] = row.get("attempts", 1) + 1
                row.update(_outcome_fields(row.get("label"), done[key]))
                row["robots"] = robots_verdict(rules, row.get("source_url"))
            if tried:
                # 저장된 표시는 지우지 않고, 최종 파일 이름까지 반영해 다시 판정한다.
                row["personal_data_suspected"] = flagged(row)
                write_manifest(out, rows)  # 이 줄의 보완을 확정한다(세 번째 세션 오류도 적은 뒤 멈춘다).
                if row.get("reason") == PERSONAL_BLOCK:
                    spread_blocks()
            if browser_errors >= 3:
                raise BrowserError("브라우저 오류가 거듭되어 보완 수집을 멈춥니다.")
    finally:
        if browser is not None:
            _quietly(browser.quit)
    return {"requested": len(done), "by_stage_status": dict(stages)}


def _quietly(action) -> None:
    try:
        action()
    except Exception:  # 종료 정리 실패는 결과 기록을 막지 않는다.
        pass


# --- 브라우저 ---

_WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class DevToolsSocket:
    """이 컴퓨터의 Chrome DevTools 페이지 대상에 붙는 최소 웹소켓 클라이언트(RFC 6455). 문서 탐색 가로채기에만 쓴다."""

    def __init__(self, url: str, timeout: float = 30, connection=None):
        parts = urlsplit(url)
        if parts.scheme != "ws" or parts.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("DevTools 주소는 이 컴퓨터의 ws:// 주소여야 합니다.")
        self.timeout = timeout
        self.sock = connection or socket.create_connection((parts.hostname, parts.port), timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {parts.path} HTTP/1.1\r\nHost: {parts.hostname}:{parts.port}\r\n"
                           f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                           f"Sec-WebSocket-Version: 13\r\n\r\n").encode())
        self.buffer = b""
        while b"\r\n\r\n" not in self.buffer:
            self.buffer += self._recv()
        head, self.buffer = self.buffer.split(b"\r\n\r\n", 1)
        accept = base64.b64encode(hashlib.sha1((key + _WEBSOCKET_GUID).encode()).digest()).decode()
        lines = [line.lower() for line in head.decode("latin-1").split("\r\n")]
        if not lines[0].startswith("http/1.1 101") or f"sec-websocket-accept: {accept}".lower() not in lines:
            raise BrowserError("DevTools 웹소켓 연결을 확인할 수 없습니다.")
        self.next_id = 0

    def _recv(self) -> bytes:
        chunk = self.sock.recv(65536)
        if not chunk:
            raise BrowserError("DevTools 연결이 끊겼습니다.")
        return chunk

    def _exact(self, size: int) -> bytes:
        while len(self.buffer) < size:
            self.buffer += self._recv()
        data, self.buffer = self.buffer[:size], self.buffer[size:]
        return data

    def _frame(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        size = len(payload)
        if size < 126:
            length = bytes([0x80 | size])
        elif size < 1 << 16:
            length = bytes([0x80 | 126]) + struct.pack("!H", size)
        else:
            length = bytes([0x80 | 127]) + struct.pack("!Q", size)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        self.sock.sendall(bytes([0x80 | opcode]) + length + mask + masked)

    def send(self, method: str, params: dict | None = None) -> int:
        self.next_id += 1
        self._frame(1, json.dumps({"id": self.next_id, "method": method, "params": params or {}}).encode())
        return self.next_id

    def receive(self) -> dict:
        message = b""
        while True:
            first, second = self._exact(2)
            size = second & 0x7F
            if size == 126:
                size = struct.unpack("!H", self._exact(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self._exact(8))[0]
            mask = self._exact(4) if second & 0x80 else b""
            payload = self._exact(size)
            if mask:
                payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
            opcode = first & 0x0F
            if opcode == 9:  # ping
                self._frame(10, payload)
                continue
            if opcode == 8:
                raise BrowserError("DevTools 연결이 닫혔습니다.")
            if opcode in (0, 1, 2):
                message += payload
                if first & 0x80:
                    return json.loads(message)

    def call(self, method: str, params: dict | None = None, on_event=lambda message: None) -> dict:
        number = self.send(method, params)
        while True:
            message = self.receive()
            if message.get("id") == number:
                if "error" in message:
                    raise BrowserError(f"DevTools {method} 오류: {message['error'].get('message')}")
                return message.get("result", {})
            on_event(message)

    def pump(self, on_event, until, timeout: float, clock=time.monotonic) -> None:
        deadline = clock() + timeout
        while not until():
            if clock() > deadline:
                raise BrowserError("DevTools 응답을 기다리다 시간을 초과했습니다.")
            on_event(self.receive())

    def close(self) -> None:
        self.sock.close()


# 첨부는 화면으로 열지 않는다. 같은 출처 빈 문서에서 요청 주소를 그대로 받아 스트림을 한도+1바이트까지만 읽고,
# 전체 시간이 지나면 AbortController로 요청 자체를 취소한다.
_BROWSER_FETCH = """
const [url, limit, timeoutMs, done] = arguments;
const controller = new AbortController();
const timer = setTimeout(() => controller.abort(), timeoutMs);
const finish = (value) => { clearTimeout(timer); done(value); };
(async () => {
  const response = await fetch(url, {credentials: "include", redirect: "manual", cache: "no-store",
                                     signal: controller.signal});
  if (response.type === "opaqueredirect") return finish({redirect: true});
  const reader = response.body && response.body.getReader();
  const declared = Number(response.headers.get("content-length") || 0);
  if (declared > limit) {
    if (reader) await reader.cancel();
    return finish({status: response.status, url: response.url, too_large: declared});
  }
  const chunks = [];
  let size = 0;
  while (reader) {
    const {done: end, value} = await reader.read();
    if (end) break;
    size += value.length;
    if (size > limit) {
      await reader.cancel();
      return finish({status: response.status, url: response.url, too_large: size});
    }
    chunks.push(value);
  }
  let binary = "";
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i += 32768) binary += String.fromCharCode(...chunk.subarray(i, i + 32768));
  }
  finish({status: response.status, url: response.url, type: response.headers.get("content-type"),
          disposition: response.headers.get("content-disposition"), body: btoa(binary)});
})().catch((error) => finish(error && error.name === "AbortError" ? {timeout: true} : {error: String(error)}));
"""
_WEBRTC_PREFS = {"webrtc.ip_handling_policy": "disable_non_proxied_udp", "webrtc.multiple_routes_enabled": False,
                 "webrtc.nonproxied_udp_enabled": False}
_BROWSER_PREFS = {**_WEBRTC_PREFS, "download.prompt_for_download": False,
                  "profile.managed_default_content_settings.images": 2}


def browser_arguments(addresses: dict[str, str], profile: Path) -> list[str]:
    """허용 호스트만 확인한 공인 IP로 풀고(나머지 이름은 NOTFOUND), https·443 밖과 IP 직접 요청은 닿지 않는 프록시로 보낸다.

    프로필·디스크 캐시는 profile(출력 폴더 아래 임시 폴더)에 둔다.
    """
    hosts = sorted(addresses)
    mapped = [f"MAP {host} {'[' + addresses[host] + ']' if ':' in addresses[host] else addresses[host]}"
              for host in hosts]
    return ["--headless=new",
            "--host-resolver-rules=" + ", ".join([*mapped, "MAP * ~NOTFOUND"]),
            "--proxy-server=http://127.0.0.1:1",
            "--proxy-bypass-list=" + ";".join([*(f"https://{host}:443" for host in hosts), "<-loopback>"]),
            f"--user-data-dir={profile}", f"--disk-cache-dir={profile / 'cache'}"]


class ChromeDownloader:
    """설치된 Chrome을 헤드리스로 띄운다. Selenium Manager는 오프라인·통계 없음으로 이미 받아 둔 드라이버만 쓴다(README).

    첨부·원문은 화면으로 열지 않고 내려받기 관리자는 거부한다. 모든 문서 탐색은 DevTools로 가로채, 수집기가 직접 응답하는
    같은 출처 빈 문서(CONTEXT_PATH, text/plain)만 열고 나머지는 네트워크로 보내지 않고 막는다. 첨부는 그 문서에서 fetch로
    받는다. 프로필·디스크 캐시는 root(출력 폴더) 아래 임시 폴더에 두고 끝나면 지운다.
    """

    def __init__(self, root: Path, *, driver=None, devtools=None):
        """driver·devtools는 시험이 바꿔 끼운다. 준비 중 어디서 실패해도 띄운 브라우저와 프로필을 정리한다."""
        self.profile: Path | None = None
        self.driver, self.devtools, self.context = driver, devtools, None
        try:
            if driver is None:
                os.environ["SE_OFFLINE"] = "true"  # Selenium Manager가 드라이버 확인·내려받기로 밖에 나가지 않게 한다.
                os.environ["SE_AVOID_STATS"] = "true"
                from selenium import webdriver

                addresses = {host: public_address(host) for host in sorted(PAGE_HOSTS | FILE_HOSTS)}
                self.profile = Path(tempfile.mkdtemp(prefix=".chrome-", dir=root))
                options = webdriver.ChromeOptions()
                for argument in browser_arguments(addresses, self.profile):
                    options.add_argument(argument)
                options.add_experimental_option("prefs", _BROWSER_PREFS)
                self.driver = webdriver.Chrome(options=options)
                address = self.driver.capabilities["goog:chromeOptions"]["debuggerAddress"]
                target = self.driver.execute_cdp_cmd("Target.getTargetInfo", {})["targetInfo"]["targetId"]
                self.devtools = DevToolsSocket(f"ws://{address}/devtools/page/{target}")
            self.driver.execute_cdp_cmd("Browser.setDownloadBehavior", {"behavior": "deny"})
            self.driver.set_page_load_timeout(60)
            self.driver.set_script_timeout(transfer_seconds(LARGE_MAX_BYTES) + 60)
            self.devtools.call("Page.enable")
            self.devtools.call("Fetch.enable", {"patterns": [
                {"urlPattern": "*", "resourceType": "Document", "requestStage": "Request"}]})
        except BaseException as error:
            _quietly(self.quit)
            if isinstance(error, Exception) and not isinstance(error, ValueError):
                raise BrowserError(f"브라우저를 띄울 수 없습니다: {type(error).__name__}: {error}") from None
            raise

    def _open_context(self, host: str) -> None:
        """같은 출처 빈 문서를 연다. 이 주소의 문서 요청은 수집기가 직접 응답하고, 다른 문서 요청은 모두 막는다."""
        target = f"https://{host}{CONTEXT_PATH}"
        if self.context == host and self.driver.current_url == target:
            return
        self.context = None
        state = {"served": False, "loaded": False}

        def on_event(message: dict) -> None:
            method, params = message.get("method"), message.get("params") or {}
            if method == "Fetch.requestPaused":
                if params.get("request", {}).get("url") == target:
                    self.devtools.send("Fetch.fulfillRequest", {
                        "requestId": params["requestId"], "responseCode": 200, "body": "",
                        "responseHeaders": [{"name": "Content-Type", "value": "text/plain; charset=utf-8"}]})
                    state["served"] = True
                else:
                    self.devtools.send("Fetch.failRequest",
                                       {"requestId": params["requestId"], "errorReason": "BlockedByClient"})
            elif method == "Page.loadEventFired" and state["served"]:
                state["loaded"] = True

        result = self.devtools.call("Page.navigate", {"url": target}, on_event)
        if result.get("errorText"):
            raise BrowserError(f"빈 문서를 열 수 없습니다: {result['errorText']}")
        self.devtools.pump(on_event, lambda: state["loaded"], 15)
        if (self.driver.current_url != target
                or self.driver.execute_script("return document.contentType") != "text/plain"):
            raise BrowserError(f"{host}의 같은 출처 빈 문서를 확인할 수 없습니다.")
        self.context = host

    def download(self, url: str, limit: int) -> dict:
        url = checked_url(url, FILE_HOSTS)
        try:
            self._open_context(urlsplit(url).hostname)
            got = self.driver.execute_async_script(_BROWSER_FETCH, url, limit, int(transfer_seconds(limit) * 1000))
        except Exception as error:  # 빈 문서·DevTools·드라이버·연결 예외는 모두 세션 오류다.
            self.context = None
            if isinstance(error, BrowserError):
                raise
            raise BrowserError(f"브라우저 오류: {type(error).__name__}") from None
        if not isinstance(got, dict):
            raise BrowserError(f"브라우저 요청 결과를 확인할 수 없습니다: {type(got).__name__}")
        if got.get("timeout"):
            raise ValueError("브라우저 응답의 대기 시간을 초과했습니다.")
        if got.get("redirect"):
            raise RejectedHost("리디렉션 응답은 따르지 않습니다.")  # 그 첨부의 재시도 없는 거부
        if got.get("error"):
            raise ValueError("브라우저 요청이 응답을 받지 못했습니다.")  # 전송 실패: 그 항목의 일시 실패
        if got.get("url") != url:
            raise RejectedHost("요청한 주소와 다른 주소의 응답입니다.")
        if got.get("too_large"):
            raise ValueError("브라우저 응답이 허용 크기를 초과했습니다.")
        status = got.get("status")
        if isinstance(status, int) and status >= 500:
            raise SourceHTTPError(status, "브라우저")
        if status == 403 and _PERSONAL_BLOCK_TEXT in base64.b64decode(got.get("body") or "").decode("utf-8", "replace"):
            raise ValueError(PERSONAL_BLOCK)  # shortcut: 브라우저 단계만 가린다. HTTP 단계에서도 보이면 같은 판별을 넣는다.
        if status != 200:
            raise ValueError(f"HTTP {status}")
        return {"raw": base64.b64decode(got["body"]), "content_type": got.get("type"),
                "disposition": got.get("disposition"), "final_url": url}

    def quit(self) -> None:
        try:
            if self.devtools is not None:
                _quietly(self.devtools.close)
            if self.driver is not None:
                self.driver.quit()
        finally:
            if self.profile is not None:
                shutil.rmtree(self.profile, ignore_errors=True)  # 이 브라우저가 만든 프로필·캐시만 지운다.


# --- 보고서 ---

_KNOWN_LABELS = frozenset(_KINDS.values()) | {"other"} | PAGE_HOSTS | FILE_HOSTS


def _label(value: str | None) -> str | None:
    """게시판 종류·허용 호스트만 그대로 내고, 확인하지 않은 호스트(추가 주소·외부 누리집 등)는 고정 분류로 모은다."""
    return value if value is None or value in _KNOWN_LABELS else "기타 호스트"


def _board_label(row: dict) -> str | None:
    """미디어센터 강좌 목록은 수집기가 만든 그 주소의 줄만 그 종류로 센다. 옛 줄(같은 이름의 외부 호스트)은 종전대로다."""
    center = row.get("official_url") == ASMEDIA_CATALOG_URL and row.get("board") == ASMEDIA_KIND
    return ASMEDIA_KIND if center else _label(row["board"])


def _host(url: str | None, center: bool = False) -> str | None:
    """center는 미디어센터 포스터 줄(origin=asmedia)이다. 다른 줄이 가리킨 센터 파일은 종전대로 기타 호스트다."""
    try:
        host = urlsplit(url).hostname if url else None
        return host if center and host == ASMEDIA_HOST else _label(host)
    except ValueError:
        return "기타 호스트"


def _reason_class(reason: str | None) -> str:
    """자유 형식 사유 대신 고정 분류만 낸다(HTTP 상태 코드와 개인정보 차단 사유만 그대로)."""
    if reason is None:
        return "없음"
    if reason == PERSONAL_BLOCK:
        return reason
    match = re.fullmatch(r"HTTP ([0-9]{3})", reason)
    return f"HTTP {match[1]}" if match else "기타"


def summarize(rows: list[dict], expected: list[str] = ()) -> dict:
    """manifest를 읽기만 해서 센다. 옛 형식 줄(absent_since·stale 등)도 그대로 센다.

    목록에는 표기 이름·주소·파일 경로·자유 형식 사유를 싣지 않고 고정 분류별 건수와 호스트까지만 낸다. 개인정보 의심
    줄(저장된 표시 OR 지금 재판정)은 어떤 집계에 넣기 전에 떼어 상태·종류별 건수만 내고 호스트·크기도 싣지 않는다. 공지·원문
    수와 대조 해시의 저장 줄 수만 전체 줄로 센다(식별자 개수와 사용자가 준 해시의 일치 수뿐이다).
    """
    current = rows
    personal = [row for row in current if flagged(row)]
    rows = [row for row in current if not flagged(row)]
    files = [row for row in rows if row.get("attachment_index") is not None]
    saved = {row["sha256"]: row for row in files if row["status"] in SAVED}
    formats: dict[str, dict] = defaultdict(lambda: {"files": 0, "bytes": 0, "min": None, "max": None})
    for row in saved.values():
        entry = formats[row["format_by_header"]]
        entry["files"] += 1
        entry["bytes"] += row["bytes"]
        entry["min"] = row["bytes"] if entry["min"] is None else min(entry["min"], row["bytes"])
        entry["max"] = row["bytes"] if entry["max"] is None else max(entry["max"], row["bytes"])
    # 같은 첨부는 주소로, 주소가 없는 스크립트 링크는 (원문, 표기 이름)으로 한 번만 센다.
    item_key = lambda row: row.get("source_url") or (row["official_url"], row.get("label") or row["attachment_index"])  # noqa: E731
    rank = lambda row: (row["status"] in SAVED, row.get("reason") == PERSONAL_BLOCK, str(row.get("kind")))  # noqa: E731

    def representatives(group: list[dict]) -> dict:
        """같은 첨부의 줄은 저장 줄, 개인정보 차단 줄, 종류 이름 순으로 하나를 골라 센다. 모두 같으면 전처럼 뒤 줄로 센다."""
        chosen: dict = {}
        for row in group:
            if item_key(row) not in chosen or rank(row) >= rank(chosen[item_key(row)]):
                chosen[item_key(row)] = row
        return chosen

    items = representatives(files)
    by_page = {row["official_url"]: row for row in rows}
    personal_files = [row for row in personal if row.get("attachment_index") is not None]
    personal_items = representatives(personal_files)

    def stage(row: dict) -> str:
        return f"{row.get('fetch_method')}{'_large' if row.get('size_limit') == LARGE_MAX_BYTES else ''}"

    def mismatched(group: dict) -> list[dict]:
        return [row for row in group.values() if row.get("format_match") is False]

    def page_failures(group: list[dict]) -> list[dict]:
        return [row for row in group if row["status"] in ("page_failed", "parse_failed")]

    return {
        "notices": len({row["event_id"] for row in current if row.get("event_id")}),
        "document_versions": len({row["document_version_id"] for row in current if row.get("document_version_id")}),
        "official_urls": len({row["official_url"] for row in current}),
        "rows_by_status": dict(Counter(row["status"] for row in rows)),
        "file_rows_by_kind": dict(Counter(row.get("kind") for row in files)),
        "items": len(items),
        "items_by_kind_status": dict(Counter(f"{row.get('kind')}:{row['status']}" for row in items.values())),
        "saved_items_by_stage": dict(Counter(stage(row) for row in items.values() if row["status"] in SAVED)),
        "unresolved_by_class": dict(Counter(
            f"{row.get('kind')}:{row['status']}:{stage(row)}:{_reason_class(row.get('reason'))}:{_host(row.get('source_url'), row.get('origin') == 'asmedia')}"
            for row in items.values() if row["status"] not in SAVED)),
        "items_by_robots": dict(Counter(str(row.get("robots")) for row in items.values())),
        "saved_files": len(saved),
        "saved_files_by_kind": dict(Counter(row.get("kind") for row in saved.values())),
        "saved_bytes": sum(row["bytes"] for row in saved.values()),
        "formats": dict(sorted(formats.items(), key=lambda item: -item[1]["files"])),
        "extension_formats": dict(Counter(str(row.get("format_by_extension")) for row in items.values())),
        "pages_by_board": dict(Counter(str(_board_label(row)) for row in by_page.values())),
        "parsers": dict(Counter(str(row.get("parser")) for row in by_page.values())),
        "mismatches": dict(Counter(f"{row.get('kind')}:{row.get('format_by_extension')}->{row.get('format_by_header')}:"
                                   f"{_host(row.get('source_url'), row.get('origin') == 'asmedia')}" for row in mismatched(items))),
        "page_failures": dict(Counter(f"{row['status']}:{_board_label(row)}" for row in page_failures(rows))),
        # 개인정보 의심 줄은 고정 분류 건수만 낸다(호스트·크기 없음).
        "personal_data_suspected_rows": len(personal),
        "personal_data_suspected_files": len({row["sha256"] for row in personal_files if row["status"] in SAVED}),
        "personal_rows_by_status": dict(Counter(row["status"] for row in personal)),
        "personal_file_rows_by_kind_status": dict(Counter(f"{row.get('kind')}:{row['status']}" for row in personal_files)),
        "mismatches_personal": len(mismatched(personal_items)),
        "failures_personal": len(page_failures(personal)) + sum(
            1 for row in personal_items.values() if row["status"] not in SAVED),
        "expected": {digest: sum(1 for row in current if row.get("sha256") == digest and row["status"] in SAVED)
                     for digest in expected},
    }


def _sha256_argument(value: str) -> str:
    if re.fullmatch(r"[0-9A-Fa-f]{64}", value) is None:
        raise argparse.ArgumentTypeError("--expect는 SHA-256(64자리 16진수)만 받습니다.")  # 받은 값은 다시 싣지 않는다.
    return value.lower()


def main() -> int:
    parser = CollectionArguments(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True, parser_class=CollectionArguments)
    run = commands.add_parser("collect", help="공개 공지의 원문 첨부를 HTTP로 내려받아 manifest.jsonl을 쓴다.")
    run.add_argument("--out", required=True, type=Path,
                     help="같은 저장소 본 작업 트리(worktree면 본 저장소)의 data/private 바로 아래 폴더")
    run.add_argument("--event-archive", required=True, type=Path,
                     help="행사 API 보관 묶음 폴더(page-N.json). 공개 API 원문 주소는 apiKey 없이 응답하지 않는다.")
    run.add_argument("--welfare-archive", type=Path,
                     help="복지 API 보관 묶음 폴더(detail-WLF….xml). 복지로 상세 화면은 스크립트로 그려진다.")
    run.add_argument("--extra-url", action="append", default=[], help="공개본 밖에서 함께 받을 원문 주소(반복 가능)")
    supplement = commands.add_parser("complete", help="받지 못한 첨부를 브라우저·50MiB 한도로 보완한다.")
    supplement.add_argument("--out", required=True, type=Path)
    summary = commands.add_parser("report", help="manifest.jsonl을 읽기만 해서 요약을 표준 출력으로 낸다(파일을 쓰지 않음).")
    summary.add_argument("--out", required=True, type=Path)
    summary.add_argument("--expect", action="append", default=[], type=_sha256_argument,
                         help="대조할 SHA-256(64자리 16진수, 반복 가능)")
    args = parser.parse_args()
    log = lambda message: print(message, file=sys.stderr, flush=True)  # noqa: E731
    try:
        if args.action == "report":
            with OutputDir(args.out, write=False) as out:
                rows = read_manifest(out) if out.exists(None, "manifest.jsonl") else None
            if rows is None:
                raise ValueError("manifest.jsonl이 없습니다.")
            result = summarize(rows, args.expect)
        else:
            with OutputDir(args.out, create=args.action == "collect") as out:  # complete는 없는 폴더를 만들지 않는다.
                if args.action == "collect":
                    result = collect(out, lambda: _request(fetch_url, API_URL, {}, lambda _: None),
                                     event_archive=args.event_archive, welfare_archive=args.welfare_archive,
                                     extra_urls=args.extra_url, log=log)
                else:
                    result = complete(out, browser_factory=ChromeDownloader, log=log)
    except (ValueError, OSError, ImportError) as error:
        print(f"첨부 수집 실패: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
