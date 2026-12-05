"""첨부 판독 공통 부분: 상한값, 블록 모음, 원문 번호 체계, 안전한 XML 파싱, 하위 프로세스 실행."""
import functools
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
import xml.etree.ElementTree as ET
from xml.parsers import expat
from collections import Counter

READER_VERSION = "attachment-reader-v1"
MAX_FILE_BYTES = 50_000_000
EXPANDED_LIMIT = 200 * 1024 * 1024  # ZIP·HWP 압축 해제로 실제 읽은 바이트 총량
ENTRY_LIMIT = 64 * 1024 * 1024  # 압축 안 항목·OLE 스트림 하나
ZIP_ENTRIES = 10_000
TEXT_LIMIT = 2 * 1024 * 1024  # 블록 텍스트 UTF-8 총량
MAX_BLOCKS = 200_000
XML_DEPTH = 256
XML_ELEMENTS = 500_000  # XML 부분 하나의 요소 수(실제 문서 최대 약 3만)
MAX_RECORDS = 500_000  # HWP 본문 레코드 수(실제 문서 최대 약 1만)
MAX_PDF_PAGES = 100
OCR_MAX_PIXELS = 40_000_000
TOOL_OUTPUT_LIMIT = 1024 * 1024  # 외부 도구가 표준 출력으로 내는 양(pdfinfo 등)
OCR_NUMBER_CONFIDENCE = 60  # 이보다 신뢰도가 낮은 OCR 줄의 번호는 쓰지 않는다
PICTURE_EXPANDED_LIMIT = 100 * 1024 * 1024  # 문서 안 그림을 풀어 읽는 양(본문 예산과 따로)
QUOTE_LINES = 40  # 인용 법령 영역이 이만큼 이어지도록 끝나지 않으면 귀속을 확정할 수 없다
ROOT = Path(__file__).resolve().parents[2]


@functools.lru_cache(maxsize=1)
def _main_private():
    """worktree면 같은 저장소 본 작업 트리(Git 공용 디렉터리의 부모)의 data/private. 수집기가 쓰는 곳이다."""
    try:
        common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                                capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(os.path.realpath(Path(common).parent / "data/private")) if common else None


def private_folder(path, what):
    """path의 실제 경로(링크를 푼 경로)가 이 저장소의 data/private(worktree면 본 작업 트리의 것도) 아래 폴더면 그
    경로를, 아니면 만들기 전에 ValueError를 낸다. 판독 작업 폴더와 일괄 판독 출력 폴더가 같은 판정을 쓴다."""
    folder = Path(os.path.realpath(path))
    inside = lambda root: root is not None and folder != root and folder.is_relative_to(root)  # noqa: E731
    if not (inside(Path(os.path.realpath(ROOT / "data/private"))) or inside(_main_private())):  # git은 필요할 때만
        raise ValueError(f"{what}는 저장소 data/private 아래 폴더여야 합니다")
    return folder


def work_root():
    """판독 작업 파일(묶음 속 PDF 사본·그림 원본 등)을 두는 폴더. 원문 사본이므로 Git 제외 data/private 아래에 둔다.
    MYAI_READING_WORK로 바꿀 수 있지만(격리 판독의 부모가 작업자에게 넘긴다) 실제 경로가 이 저장소의
    data/private 아래가 아니면 만들기 전에 거부한다(private_folder)."""
    folder = private_folder(os.environ.get("MYAI_READING_WORK") or ROOT / "data/private/reading-work", "MYAI_READING_WORK")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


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
        self.entries_left = ZIP_ENTRIES  # ZIP 항목 수(묶음 안 문서까지 함께 센다)
        self._pictures = None

    def pictures(self):
        """문서 안 그림용 예산. 그림이 본문 예산을 다 써서 뒤 본문이 잘리지 않게 따로 센다(묶음 전체가 함께 씀)."""
        if self._pictures is None:
            self._pictures = Budget(PICTURE_EXPANDED_LIMIT)
        return self._pictures

    def take(self, count):
        self.left -= count
        if self.left < 0:
            raise Stop("expansion_limit")

    def take_entries(self, count):
        self.entries_left -= count
        if self.entries_left < 0:
            raise Stop("zip_entry_limit")


# 원문 번호 체계. 날짜("2026. 11.", "12. 17.(목)")는 번호로 보지 않는다.
_HANGUL = "가나다라마바사아자차카타파하"
_NUMBERING = [(style, re.compile(pattern)) for style, pattern in (
    # 조례·법률 조문 제목 "제3조(지원대상) …". 괄호 뒤에 조사가 붙은 인용 "제33조(…)에 따른"과 "제3조에 따른"은 아님
    ("제N조", r"제\s?\d{1,3}\s?조(?:의\s?\d{1,2})?(?=\s*\([^()]{1,40}\)(?:\s|$))"),
    ("(N)", r"\(\d{1,2}\)"),
    ("(가)", rf"\([{_HANGUL}]\)"),
    ("N-N.", r"\d{1,2}-\d{1,2}\.?(?=\s)"),  # "1-1. 사업개요", "3-2 운영"(전화번호 "031-…"는 아님)
    ("N.", r"\d{1,2}\.(?!\d)"),
    ("가.", rf"[{_HANGUL}]\."),
    ("N)", r"\d{1,2}\)"),
    ("가)", rf"[{_HANGUL}]\)"),
    ("①", r"[①-⑳]"),
    ("Ⅰ.", r"[Ⅰ-Ⅹ]\.?"),
)]
_DATE = re.compile(r"\d{1,2}\.\s*\d{1,2}\.(?!\d)")  # 연도 없는 날짜 "9. 15. (화)", "25. 08. 11"


def numbering(text, bare=False):
    """문단 앞머리의 원문 번호, 형식, 순서값을 돌려준다. 없으면 (None, None, None)."""
    text = text.lstrip()
    for style, pattern in _NUMBERING:
        match = pattern.match(text)
        if match:
            if style == "N." and _DATE.match(text):
                return None, None, None
            numbers = re.findall(r"\d+", match.group())
            value = int(numbers[0]) if style == "제N조" else int(numbers[-1]) if style == "N-N." else _ordinal(match.group())
            return match.group(), style, value
    if bare:
        # PDF 머리글 상자 번호 "5   채용일정": 넓은 공백으로 나눈 조각이 숫자와 제목 둘뿐일 때만
        parts = re.split(r"\s{2,}", text.strip())
        if len(parts) == 2 and re.fullmatch(r"\d{1,2}", parts[0]) and not parts[1][:1].isdigit():
            return parts[0], "N", int(parts[0])
    return None, None, None


def _ordinal(marker):
    core = marker.strip("().")
    if "①" <= core <= "⑳":
        return ord(core) - ord("①") + 1
    if "Ⅰ" <= core <= "Ⅹ":
        return ord(core) - ord("Ⅰ") + 1
    return _HANGUL.index(core) + 1 if core in _HANGUL else int(core)


# 오탐이 실제로 나온 형식만 이어짐을 본다: "(사)" 같은 약칭, PDF 표 행 첫 칸의 숫자.
# 다른 형식까지 보면 앞 항이 표 상자·자동 번호에 있는 공고에서 뒤 항 번호가 줄줄이 빠진다.
_STRICT = {"(가)", "N"}


def _continues(outline, style, value):
    """번호가 이어지는지. "(가)"는 1이거나 직전 값의 1~3 뒤이거나 처음이면 3 이하.
    PDF 점 없는 번호는 표의 연번과 섞이므로 처음은 1, 이후 정확히 1씩만 받는다."""
    previous = next((seen_value for seen, _, seen_value in outline if seen == style), None)
    if style == "N":
        return value == 1 if previous is None else value == previous + 1
    if value == 1:
        return True
    return 0 < value - previous <= 3 if previous is not None else value <= 3


# 공고문 안에 인용한 법령: "「공직선거법」제60조(결격사유)"처럼 조문 제목 괄호로 끝나는 줄부터 그 법령의 번호가
# 공고 항 번호와 섞인다. 줄이 바뀐 근거 문장("「…」제13조, 같은 법 시행령 …")은 인용 머리가 아니다.
_CITATION = re.compile(r"\s*(?:[①-⑳]\s*)?「[^」]{1,60}」\s*제\s?\d+\s?조(?:의\s?\d{1,2})?\s*\([^()]{1,40}\)\s*$")


def _heading_like(text, marker):
    """번호 뒤가 짧은 제목인지(인용 법령의 긴 조문이 아닌 공고 항 제목)."""
    title = text.lstrip()[len(marker):]
    return len(re.sub(r"\s+", "", title)) <= 20 and "「" not in title and not re.search(r"제\s?\d+\s?조", title)


class Doc:
    """판독 중인 파일(또는 ZIP 안 항목) 하나의 블록·표시·통계를 모은다."""

    def __init__(self, deadline, emit=None, prefix=None, prior=0):
        self.blocks = []
        self.size = 0
        self.outline = []  # (형식, 번호, 순서값) 쌓기. 같은 형식이 다시 나오면 그 아래를 닫는다.
        self.flags = set()
        self.stats = Counter()
        self.reason = None  # 멈추지 않고 일부만 읽은 사유
        self.deadline = deadline
        self.emit = emit
        self.tables = 0
        self.format = None  # 형식이 확정되면 채운다
        self.prefix = prefix or {}  # ZIP 묶음 안 항목이면 {"entry": 이름}
        self.prior = prior  # 같은 결과에 앞서 들어간 블록 수(블록 수 상한용)
        self.quote = None  # 인용 법령 영역이면 시작할 때의 outline(공고 항)
        self.quote_lines = 0
        self.quote_law = []  # 인용 구간 법령 번호의 (형식, 값) 쌓기(공고 outline과 같은 규칙: 같은 형식이 다시 나오면 아래 단계를 닫는다)
        self.unsure = False  # 인용 구간의 귀속을 확정할 수 없게 됐다(출력 outline을 비우고 번호도 쌓지 않는다)
        self.listing = False  # "붙임 1. …" 첨부 목록 구간이면 번호를 outline에 쌓지 않는다
        self.list_last = 0  # 첨부 목록의 마지막 번호
        self.form = None  # 서식 구간이면 그 서식 제목
        self.pictures = 0  # 문서 안 그림 순번
        self.tools = {}  # 쓴 외부 도구의 판
        self.ocr_quality = []  # OCR한 쪽·그림마다 품질 요약
        self.unread_pages = None  # PDF에서 못 읽은 쪽
        self.duplicate_pages = []  # 앞 쪽과 그림이 같아 다시 읽지 않은 쪽 {"page", "same_as"}
        self.media = None  # 형식별 판독기가 그림 바이트를 꺼낼 때 쓰는 상태
        self.entries = None  # ZIP 묶음이면 안의 항목별 결과
        self.unreadable = set()  # 내용을 검사하지 못한 ZIP 항목(앞 검사·전체 읽기에서 깨짐)

    def reset(self):
        """새 구역·문서·서식에서 번호 맥락과 서식 구간을 비운다."""
        self.forget()
        self.form = None

    def forget(self):
        """번호 맥락만 비운다(서명란·자동 번호). 서식 구간은 서식 안이므로 유지한다."""
        self.outline.clear()
        self.quote = None
        self.unsure = False
        self.listing = False

    def shown(self):
        """지금 블록에 실을 (outline, 인용 여부). 인용 구간이면 인용을 시작한 공고 항, 귀속을 확정할 수 없으면 빈 outline.
        표 칸·그림처럼 번호 맥락을 바꾸지 않는 블록도 같은 상태를 따른다."""
        if self.quote is None:
            return self.outline, False
        return ([], False) if self.unsure else (self.quote, True)

    def _count_quote(self):
        self.quote_lines += 1
        if self.quote_lines > QUOTE_LINES:
            self.unsure = True  # 너무 길게 이어지면 인용이 끝났는지 확정할 수 없다

    def _quote_step(self, marker, style, value, text, doubtful):
        """인용 구간 안의 줄 하나. 공고의 다음 항으로 확정되면 인용을 닫고, 법령의 호인지 공고의 다음 항인지 모르면
        귀속을 끊는다. 공고 항으로 확정하는 조건: 인용을 시작한 공고 항과 같은 형식의 직전+1이고, 인용 법령 번호의
        다음 값으로는 설명되지 않으며, 짧은 제목이다. 법령 번호를 공고 항으로 올리지는 않는다."""
        if doubtful:
            self.unsure = True  # 저신뢰 OCR 번호: 무엇의 번호인지 모른다
            return
        if not marker:
            return
        anchor = next((seen for kind, _, seen in self.quote if kind == style), None)
        last = next((seen for kind, seen in self.quote_law if kind == style), None)
        notice = anchor is not None and value == anchor + 1
        statute = value == (1 if last is None else last + 1)
        if notice and not statute and _heading_like(text, marker):
            self.outline, self.quote, self.unsure = list(self.quote), None, False
            return
        for index, (kind, _) in enumerate(self.quote_law):
            if kind == style:
                del self.quote_law[index:]  # "③"이 나오면 ② 아래 호 목록은 닫혔다
                break
        self.quote_law.append((style, value))
        if notice:
            self.unsure = True  # "3. 연구원"(법령 3호)인지 공고 제3항인지 모른다

    def heading(self, text):
        """머리글 상자(한 행짜리 표의 "1 | 제목")처럼 블록이 아닌 곳에 있는 번호로 outline을 갱신한다.
        번호가 이어지지 않아 기각하면 앞 항을 물려받지 않게 outline을 비운다(틀린 항보다 빈 항)."""
        marker, style, value = numbering(text, bare=True)
        if not marker or self.listing:
            return False
        if self.quote is not None:
            self._quote_step(marker, style, value, text, False)  # 인용 중 표 제목도 일반 줄과 같은 종료·귀속 해제 판정
            if self.quote is not None:
                return False
        if _continues(self.outline, style, value):
            self._push(style, marker, value)
            return True
        self.outline.clear()
        return False

    def _push(self, style, marker, value):
        for index, (seen, _, _) in enumerate(self.outline):
            if seen == style:
                del self.outline[index:]
                break
        self.outline.append((style, marker, value))

    def add(self, kind, text, location, *, track=True, bare=False, auto=False, **extra):
        self.check_time()
        if auto and track:
            self.forget()  # 자동 번호는 값을 모르므로 앞 번호를 물려주지 않는다(글자가 없는 문단도)
        text = text.strip()
        if not text:
            return
        size = len(text.encode("utf-8"))
        if self.size + size > TEXT_LIMIT:
            raise Stop("text_limit")
        if self.prior + len(self.blocks) >= MAX_BLOCKS:
            raise Stop("block_limit")
        self.size += size
        marker, style, value = numbering(text, bare)
        doubtful = False
        if marker and kind == "ocr_line" and (extra.get("confidence") or 0) < OCR_NUMBER_CONFIDENCE:
            marker, doubtful = None, True  # 잘못 읽었을 수 있는 OCR 줄의 번호는 쓰지 않는다
            if track:
                self.outline.clear()  # 새 항인지 확정 못 했으니 이 줄과 뒤 줄이 앞 항을 물려받지 않게 끊는다
        title_cell = kind == "table_cell" and location.get("row") == 1 and location.get("col") == 1
        if (track or title_cell) and boundary(text, marker, layout=bare):
            self.reset()  # 새 문서·서식·별지는 앞 공고의 번호를 물려받지 않는다
            first = text.split("\n", 1)[0]
            self.form = _title(first) if not _NOTICE_HEAD.search(re.sub(r"\s+", "", first)) else None
            self.listing, self.list_last = bool(_LISTING.match(re.sub(r"\s+", "", first))), 1
        elif track and _SIGNATURE.search(text) and len(re.sub(r"\s+", "", text)) <= 40:
            self.forget()  # 서명란·날짜 빈칸은 앞 문항 번호를 물려받지 않는다
        if track and self.listing and marker:
            if style == "N." and value == self.list_last + 1:
                self.list_last = value
            else:
                self.listing = False  # 목록 번호가 이어지지 않으면 목록은 이미 끝났다
        closing = track and self.listing and bool(_LIST_END.search(text))  # "끝."이 있는 줄까지 목록
        if track and self.quote is None and _citation_header(text):
            # 인용 법령 시작: 공고 항 번호를 고정한다. 여는 줄의 번호("① 「…」제8조(대상)")는 첫 법령 번호다
            self.quote, self.quote_lines, self.unsure = list(self.outline), 0, False
            self.quote_law = [(style, value)] if marker else []
        elif track and self.quote is not None:
            self._quote_step(marker, style, value, text, doubtful)
        if self.quote is not None:
            self._count_quote()  # 표 칸·그림도 인용 길이로 센다
        if track and self.quote is not None:
            pass  # 인용 구간의 번호는 법령의 것이라 outline에 쌓지 않는다
        elif track and self.listing:
            pass  # 첨부 목록 "2. …"~"8. …"은 본문 항 번호가 아니다
        elif marker and style == "N" and track and self.outline and self.outline[0][0] != "N":
            marker = None  # 다른 번호 항 아래의 점 없는 숫자("1   중앙도서관")는 표 연번이라 본문 번호로 보지 않는다
            self.outline.clear()  # 표가 어느 항까지 이어지는지 확정 못 하므로 뒤 줄도 앞 항을 물려받지 않는다
        elif marker and style in _STRICT and not _continues(self.outline if track else [], style, value):
            marker = None  # 이어지지 않는 번호(약칭 "(사)", 표의 연번)는 번호로 보지 않는다
            if track:
                self.outline.clear()  # 번호가 불확실한 독립 항목은 앞 항을 물려받지 않는다
        elif marker and track:
            self._push(style, marker, value)
        shown, quoted = self.shown()
        block = {"kind": kind, "text": text, "location": {**self.prefix, **location}, "numbering": marker,
                 "outline": [mark for _, mark, _ in shown], **extra}
        if quoted:
            block["quoted"] = True  # 인용 법령 안: outline은 인용을 시작한 공고 항
        if track and self.listing:
            block["attachment_list"] = True  # "붙임 1. …" 목록: outline 근거로 쓰지 않는다
        if self.form:
            block["form"] = self.form  # 서식 구간(그 서식 제목). 공고 근거가 아니라 빈 서식일 수 있다
        if closing:
            self.listing = False
        if auto:
            block["auto_number"] = True  # 번호가 자동 매김이라 본문 글자에 없다
        if kind == "table_cell" and "\n" in text:  # 칸 안에서 번호로 시작하는 줄(줄 순번, 번호)
            lines = [[index, numbering(line)[0]] for index, line in enumerate(text.split("\n"), 1)]
            if any(marker for _, marker in lines):
                block["line_numbering"] = [pair for pair in lines if pair[1]]
        self.blocks.append(block)
        self.stats[kind] += 1
        if self.emit:
            self.emit(block)

    def picture(self, location, name, size=None):
        """그림 표시 블록(글자 없음)을 내고, 그림 속 글자에 쓸 위치(그림 순번 포함)를 돌려준다."""
        self.check_time()
        if self.prior + len(self.blocks) >= MAX_BLOCKS:
            raise Stop("block_limit")
        self.pictures += 1
        spot = {**location, "picture": self.pictures}
        if self.quote is not None:
            self._count_quote()
        shown, quoted = self.shown()
        block = {"kind": "picture", "text": "", "location": {**self.prefix, **spot}, "numbering": None,
                 "outline": [mark for _, mark, _ in shown], "binary": name, **({"quoted": True} if quoted else {})}
        if size:
            block["size_mm"] = size
        if self.form:
            block["form"] = self.form
        self.blocks.append(block)
        self.stats["pictures"] += 1
        if self.emit:
            self.emit(block)
        return spot

    def left(self):
        return self.deadline - time.monotonic()

    def check_time(self):
        if self.left() <= 0:
            raise Stop("timeout")


def _citation_header(text):
    """인용 법령 머리 줄: "「공직선거법」제60조(…)"처럼 짧은 조문 제목. "「…」제3조에 따라 … 공고합니다." 같은 문장은 아님."""
    compact = re.sub(r"\s+", "", text)
    return bool(_CITATION.match(text)) and len(compact) <= 60 and not compact.endswith(("다.", "다"))


def local(tag):
    return tag.rpartition("}")[2]


def parse_xml(data):
    """UTF-8 XML만 받는다. expat 단계에서 DOCTYPE·엔터티 선언을 거부하고 깊이·요소 수를 제한한 뒤 나무를 만든다."""
    body = data.removeprefix(b"\xef\xbb\xbf").lstrip(b" \t\r\n")
    # BOM 없는 UTF-16·UTF-7 등은 바이트 검사를 피해 갈 수 있으므로 시작·널 바이트·선언 인코딩을 먼저 본다.
    if not body.startswith(b"<") or b"\0" in data:
        raise Stop("xml_encoding")
    declared = re.match(rb"<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']*)[\"']", body)
    if declared and declared[1].lower() not in (b"utf-8", b"utf8"):
        raise Stop("xml_encoding")
    checker = expat.ParserCreate()
    depth = elements = 0

    def start(name, attributes):
        nonlocal depth, elements
        depth += 1
        elements += 1
        if depth > XML_DEPTH:
            raise Stop("xml_depth")
        if elements > XML_ELEMENTS:
            raise Stop("xml_element_limit")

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


def _size(path):
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


def run(command, seconds, env=None, watch=()):
    """외부 도구를 판독 프로세스와 같은 프로세스 묶음에서 실행한다(부모가 묶음째 끌 수 있게).
    표준 출력·오류는 메모리가 아니라 임시 파일로 받는다. 실행 중에도 그 크기와 watch로 준 (출력 파일, 상한)을
    살펴 상한을 넘으면 도구를 끄고 tool_output_limit을 낸다(디스크에 끝없이 쓰지 않게)."""
    if seconds <= 0:
        raise Stop("timeout")
    env = {**(os.environ if env is None else env), "TMPDIR": tempfile.gettempdir()}  # 도구의 임시 파일도 작업 폴더에
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen([str(part) for part in command], stdout=out, stderr=err, env=env)
        except OSError:
            raise Stop("tool_unavailable") from None
        deadline, pause = time.monotonic() + seconds, 0.002
        try:
            while process.poll() is None:
                if (max(os.fstat(out.fileno()).st_size, os.fstat(err.fileno()).st_size) > TOOL_OUTPUT_LIMIT
                        or any(_size(path) > limit for path, limit in watch)):
                    raise Stop("tool_output_limit")
                if time.monotonic() >= deadline:
                    raise Stop("timeout")
                time.sleep(pause)
                pause = min(pause * 2, 0.05)
        except Stop:
            process.kill()  # 도구는 자식 프로세스를 만들지 않는다
            process.wait()
            raise
        # 마지막으로 살핀 뒤에 도구가 끝났을 수 있으므로 끝난 직후에도 양쪽 스트림과 감시 파일을 다시 본다
        if (max(os.fstat(out.fileno()).st_size, os.fstat(err.fileno()).st_size) > TOOL_OUTPUT_LIMIT
                or any(_size(path) > limit for path, limit in watch)):
            raise Stop("tool_output_limit")
        out.seek(0)
        err.seek(0)
        data = out.read(TOOL_OUTPUT_LIMIT + 1)
        if len(data) > TOOL_OUTPUT_LIMIT:
            raise Stop("tool_output_limit")
        return process.returncode, data, err.read(64 * 1024)


_FORM_TITLE = re.compile(r"(신청서|제출서|원서|이력서|동의서|서약서|확인서|계획서|소개서|서식|양식)$")
_LISTING = re.compile(r"붙임1\.(?!\d).")  # "붙임  1. 일정표 1부." 첨부 목록 시작(공백 뺀 글). "[붙임 1] 제목"은 별지 머리
_LIST_END = re.compile(r"(^|\s)끝\.?\s*$")
_SIGNATURE = re.compile(r"\(서명|\(인\)|서명\s*또는\s*인|년\s{2,}월\s{2,}일|\d{4}\.\s{2,}\.\s{2,}\.")
_BLANK = re.compile(r"서명|\(인\)|년\s{2,}월\s{2,}일|\d{4}\.\s{2,}\.\s{2,}\.|귀하")
_ANNEX = re.compile(r"[\[<〈【(](별지|별첨|별표|붙임|첨부서류|첨부|서식|양식)|(별지|별첨|별표|붙임|첨부서류)제?\d")
_NOTICE_HEAD = re.compile(r"공고제?\d{2,4}-\d+호[\]】>)]?$")  # 새 공고문 머리: "[안성시 공고 제2026-3166호]"
_BULLETS = "·∙ㆍ•-○●◎□■◇◆※▶❍◦▪*"
_QUOTED = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|‘[^’]*’|\([^)]*\)")


def _title(line):
    """번호·글머리 없이 서식 이름으로 끝나는 짧은 줄이면 공백을 뺀 제목을 돌려준다."""
    compact = re.sub(r"\s+", "", line)
    if not compact or len(compact) > 40 or compact[0] in _BULLETS or numbering(line)[0]:
        return None  # 길이를 먼저 본다: 긴 줄에 정규식을 돌리면 닫히지 않은 괄호에서 제곱 시간이 든다
    if re.search(r"[,，、]", _QUOTED.sub("", compact)):
        return None  # "응시원서, 자기소개서, … 동의서" 같은 제출 서류 나열. 「우리사이, 플러스+」 안 쉼표는 제목의 일부
    return compact if _FORM_TITLE.search(compact) else None


def boundary(text, marker, layout=False):
    """새 문서·서식·별지가 시작하는 블록인지. 번호나 글머리가 붙은 목록 항목("가. 참가신청서")은 아니다."""
    line = text.split("\n", 1)[0].strip()
    first = re.sub(r"\s+", "", line)
    if marker or not first or first[0] in _BULLETS:
        return False
    head = re.sub(r"\s+", "", re.split(r"\s{2,}", line)[0]) if layout else first
    if _ANNEX.match(head) or _LISTING.match(first):
        return True  # 별지 머리("붙임 2   대표메뉴 예정가격")·목록 도입부("붙임  1. 일정표 1부.")는 PDF 표 행 규칙보다 먼저
    if layout and sum(len(part) > 1 for part in re.split(r"\s{2,}", line)) > 1:
        return False  # PDF 한 줄에 여러 칸이 섞인 표 행. "서   약   서"처럼 글자를 띄운 제목은 통과한다.
    return bool(_title(line)) or (len(first) <= 40 and bool(_NOTICE_HEAD.search(first)))


def form_signals(blocks, stats):
    """빈 서식 추정 근거. 앞쪽 블록의 앞 3줄에 서식 제목이 있고 빈 칸 비율이나 기입 표시가 있으면 likely_blank."""
    title = next((found for block in blocks[:15] for line in block["text"].split("\n")[:3]
                  if (found := _title(line))), None)
    cells = stats.get("table_cells", 0)
    ratio = round(stats.get("empty_table_cells", 0) / cells, 2) if cells else None
    markers = sum(len(_BLANK.findall(block["text"])) for block in blocks)
    sections, current = [], None  # 서식 구간: 서식 제목 블록부터 다음 공고·서식 경계까지
    for block in blocks:
        if block.get("form") != current:
            current = block.get("form")
            if current:
                sections.append({"title": current, "start": block["location"]})
    return {"likely_blank": bool(title) and ((ratio or 0) >= 0.2 or markers >= 2),
            "title": title, "empty_cell_ratio": ratio, "blank_markers": markers, "sections": sections}


_BOX_NUMBER = re.compile(r"\s*(\d{1,2}|[Ⅰ-Ⅹ])(?:\s*\.)?\s*")  # \s*\.?\s* 는 긴 공백 칸에서 제곱 시간


def box_heading(doc, cells):
    """머리글 상자: 한 행짜리 표가 빈 칸을 빼고 "번호 | 제목" 두 칸뿐이면("1 | 채용개요") 그 번호를 본문 번호로 쓴다
    ("1 | 일반 | 5만 원" 같은 표 행은 아님). 한 칸짜리면 그 칸이 "1. 제목"처럼 짧은 번호 제목일 때만. cells는 (row, col, text)."""
    if not cells or any(row != 1 for row, _, _ in cells):
        return False
    texts = [text.strip() for _, _, text in sorted(cells, key=lambda cell: cell[1] or 0)]
    filled = [text for text in texts if text]  # "1 | (간격용 빈 칸) | 공급대상"의 빈 칸은 건너뛴다
    if len(filled) == 2 and _BOX_NUMBER.fullmatch(filled[0]) and "\n" not in filled[1] and len(filled[1]) <= 40:
        return doc.heading(f"{filled[0].rstrip('.')}   {filled[1]}")
    if len(texts) == 1 and texts[0] and "\n" not in texts[0] and len(re.sub(r"\s+", "", texts[0])) <= 30:
        return doc.heading(texts[0])
    return False


def hwp_size(width, height):
    """HWPUNIT(1/7200인치) 너비·높이를 mm로."""
    try:
        return [round(int(width) / 7200 * 25.4, 1), round(int(height) / 7200 * 25.4, 1)]
    except (TypeError, ValueError):
        return None
