"""첨부 판독 공통 부분: 상한값, 블록 모음, 원문 번호 체계, 안전한 XML 파싱, 하위 프로세스 실행."""
import os
import re
import signal
import subprocess
import time
import xml.etree.ElementTree as ET
from xml.parsers import expat
from collections import Counter

READER_VERSION = "attachment-reader-v1"
MAX_FILE_BYTES = 50_000_000
EXPANDED_LIMIT = 200 * 1024 * 1024  # ZIP·HWP 압축 해제로 실제 읽은 바이트 총량
ENTRY_LIMIT = 64 * 1024 * 1024  # 압축 안 항목·OLE 스트림 하나
TEXT_LIMIT = 2 * 1024 * 1024  # 블록 텍스트 UTF-8 총량
XML_DEPTH = 256
MAX_PDF_PAGES = 100
OCR_MAX_PIXELS = 40_000_000


class Stop(Exception):
    """판독 중단. status가 없으면 읽은 블록 유무로 partial·failed·timeout을 정한다."""

    def __init__(self, reason, status=None):
        super().__init__(reason)
        self.reason = reason
        self.status = status


class Budget:
    """압축 폭탄 방어: 선언된 크기를 믿지 않고 실제로 풀어 읽은 양을 센다."""

    def __init__(self, limit=None):
        self.left = EXPANDED_LIMIT if limit is None else limit

    def take(self, count):
        self.left -= count
        if self.left < 0:
            raise Stop("expansion_limit")


# 원문 번호 체계. 날짜 "2026. 11." 같은 네 자리 숫자는 번호로 보지 않는다.
_HANGUL = "가나다라마바사아자차카타파하"
_NUMBERING = [(style, re.compile(pattern)) for style, pattern in (
    ("(N)", r"\(\d{1,2}\)"),
    ("(가)", rf"\([{_HANGUL}]\)"),
    ("N.", r"\d{1,2}\.(?!\d)"),
    ("가.", rf"[{_HANGUL}]\."),
    ("N)", r"\d{1,2}\)"),
    ("가)", rf"[{_HANGUL}]\)"),
    ("①", r"[①-⑳]"),
    ("Ⅰ.", r"[Ⅰ-Ⅹ]\.?"),
)]
# PDF 머리글 상자 번호처럼 점 없이 숫자 뒤에 넓은 공백이 오는 경우(PDF 글자층에서만 쓴다)
_BARE = re.compile(r"\d{1,2}(?=\s{2,}\S)")


def numbering(text, bare=False):
    """문단 앞머리의 원문 번호와 그 형식을 돌려준다. 없으면 (None, None)."""
    text = text.lstrip()
    for style, pattern in _NUMBERING:
        match = pattern.match(text)
        if match:
            return match.group(), style
    if bare and (match := _BARE.match(text)):
        return match.group(), "N"
    return None, None


class Doc:
    """판독 중인 파일 하나의 블록·표시·통계를 모은다."""

    def __init__(self, deadline, emit=None):
        self.blocks = []
        self.size = 0
        self.outline = []  # (형식, 번호) 쌓기. 같은 형식이 다시 나오면 그 아래를 닫는다.
        self.flags = set()
        self.stats = Counter()
        self.reason = None  # 멈추지 않고 일부만 읽은 사유
        self.deadline = deadline
        self.emit = emit
        self.tables = 0

    def add(self, kind, text, location, *, track=True, bare=False, auto=False, **extra):
        text = text.strip()
        if not text:
            return
        size = len(text.encode("utf-8"))
        if self.size + size > TEXT_LIMIT:
            raise Stop("text_limit")
        self.size += size
        marker, style = numbering(text, bare)
        title_cell = kind == "table_cell" and location.get("row") == 1 and location.get("col") == 1
        if (track or title_cell) and boundary(text, marker, layout=bare):
            self.outline.clear()  # 새 서식·별지는 앞 공고의 번호를 물려받지 않는다
        if marker and track:
            for index, (seen, _) in enumerate(self.outline):
                if seen == style:
                    del self.outline[index:]
                    break
            self.outline.append((style, marker))
        block = {"kind": kind, "text": text, "location": location, "numbering": marker,
                 "outline": [value for _, value in self.outline], **extra}
        if auto:
            block["auto_number"] = True  # 번호가 자동 매김이라 본문 글자에 없다
        self.blocks.append(block)
        self.stats[kind] += 1
        if self.emit:
            self.emit(block)

    def left(self):
        return self.deadline - time.monotonic()

    def check_time(self):
        if self.left() <= 0:
            raise Stop("timeout")


def local(tag):
    return tag.rpartition("}")[2]


def parse_xml(data):
    """UTF-8 XML만 받는다. expat 단계에서 DOCTYPE·엔터티 선언을 거부하고 깊이를 제한한 뒤 나무를 만든다."""
    body = data.removeprefix(b"\xef\xbb\xbf").lstrip(b" \t\r\n")
    # BOM 없는 UTF-16·UTF-7 등은 바이트 검사를 피해 갈 수 있으므로 시작·널 바이트·선언 인코딩을 먼저 본다.
    if not body.startswith(b"<") or b"\0" in data:
        raise Stop("xml_encoding")
    declared = re.match(rb"<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']*)[\"']", body)
    if declared and declared[1].lower() not in (b"utf-8", b"utf8"):
        raise Stop("xml_encoding")
    checker = expat.ParserCreate()
    depth = 0

    def start(name, attributes):
        nonlocal depth
        depth += 1
        if depth > XML_DEPTH:
            raise Stop("xml_depth")

    def end(name):
        nonlocal depth
        depth -= 1

    def declaration(*_):
        raise Stop("xml_declaration")

    checker.StartElementHandler, checker.EndElementHandler = start, end
    checker.StartDoctypeDeclHandler = checker.EntityDeclHandler = declaration
    checker.ExternalEntityRefHandler = checker.UnparsedEntityDeclHandler = declaration
    try:
        checker.Parse(data, True)
        return ET.fromstring(data)
    except (expat.ExpatError, ET.ParseError):
        raise Stop("xml_malformed") from None


def run(command, seconds, env=None):
    """새 세션으로 실행하고, 시간이 지나면 손자 프로세스까지 끈다."""
    if seconds <= 0:
        raise Stop("timeout")
    process = subprocess.Popen([str(part) for part in command], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True, env=env)
    try:
        out, err = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise Stop("timeout") from None
    return process.returncode, out, err


_FORM_TITLE = re.compile(r"(신청서|원서|이력서|동의서|서약서|확인서|계획서|소개서|서식|양식)$")
_BLANK = re.compile(r"서명|\(인\)|년\s{2,}월\s{2,}일|\d{4}\.\s{2,}\.\s{2,}\.|귀하")
_ANNEX = re.compile(r"[\[<〈【(](별지|별첨|별표|붙임|서식|양식)|(별지|별첨|별표|붙임)제?\d")
_NOTICE_HEAD = re.compile(r"공고제?\d{2,4}-\d+호[\]】>)]?$")  # 새 공고문 머리: "[안성시 공고 제2026-3166호]"
_BULLETS = "·∙ㆍ•-○●◎□■◇◆※▶❍◦▪*"


def boundary(text, marker, layout=False):
    """새 문서·서식·별지가 시작하는 블록인지. 번호나 글머리가 붙은 목록 항목("가. 참가신청서")은 아니다."""
    line = text.split("\n", 1)[0].strip()
    first = re.sub(r"\s+", "", line)
    if marker or not first or first[0] in _BULLETS:
        return False
    if layout and sum(len(part) > 1 for part in re.split(r"\s{2,}", line)) > 1:
        return False  # PDF 한 줄에 여러 칸이 섞인 표 행. "서   약   서"처럼 글자를 띄운 제목은 통과한다.
    if _ANNEX.match(first):
        return True
    return len(first) <= 40 and bool(_FORM_TITLE.search(first) or _NOTICE_HEAD.search(first))


def form_signals(blocks, stats):
    """빈 서식 추정 근거. 제목이 서식 이름이고 빈 칸 비율이나 기입 표시가 있으면 likely_blank."""
    title = None
    for block in blocks[:15]:
        first = re.sub(r"\s+", "", block["text"].split("\n", 1)[0])
        if len(first) <= 40 and _FORM_TITLE.search(first):
            title = first
            break
    cells = stats.get("table_cells", 0)
    ratio = round(stats.get("empty_table_cells", 0) / cells, 2) if cells else None
    markers = sum(len(_BLANK.findall(block["text"])) for block in blocks)
    return {"likely_blank": bool(title) and ((ratio or 0) >= 0.2 or markers >= 2),
            "title": title, "empty_cell_ratio": ratio, "blank_markers": markers}
