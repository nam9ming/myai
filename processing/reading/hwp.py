"""OLE(CFB) 최소 리더와 HWP 5.x 본문 판독.

외부 라이브러리 없이 MS-CFB 디렉터리·스트림만 읽는다(속성·쓰기는 다루지 않음).
보호 비트·스크립트 판정은 ACAREER DocumentWorker의 한컴 FileHeader 규칙을 옮겼다.
"""
import re
import struct
import zlib
from collections import Counter

from . import base, pdf
from .base import Stop, box_heading

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_END, _FREE = 0xFFFFFFFE, 0xFFFFFFFF


class Compound:
    """FAT·DIFAT·디렉터리·미니 스트림 섹터는 파일 안에서 한 번씩만, 예산을 먼저 센 뒤에 모은다."""

    def __init__(self, data, budget):
        if len(data) < 512 or not data.startswith(OLE_MAGIC):
            raise Stop("ole_malformed")
        shift, mini_shift = struct.unpack_from("<HH", data, 0x1E)
        if shift not in (9, 12) or mini_shift != 6:
            raise Stop("ole_malformed")
        self.data = data
        self.size = 1 << shift
        self.count = max(0, -(-len(data) // self.size) - 1)
        n_fat, first_dir, _, self.cutoff, first_mini, _, difat, n_difat = struct.unpack_from("<8I", data, 0x2C)
        if n_fat > self.count or n_difat > self.count:
            raise Stop("ole_malformed")
        locations = [s for s in struct.unpack_from("<109I", data, 0x4C) if s != _FREE]
        visited = set()
        for _ in range(n_difat):
            if len(locations) >= n_fat:  # 필요한 FAT 위치를 다 모으면 더 읽지 않는다
                break
            if difat >= self.count or difat in visited:  # DIFAT 사슬 순환·파일 밖
                raise Stop("ole_malformed")
            visited.add(difat)
            budget.take(self.size)
            entries = struct.unpack(f"<{self.size // 4}I", self._sector(difat))
            locations += [s for s in entries[:-1] if s != _FREE]
            difat = entries[-1]
        locations = locations[:n_fat]
        if len(locations) != n_fat or len(set(locations)) != n_fat or any(s >= self.count for s in locations):
            raise Stop("ole_malformed")  # 같은 FAT 섹터를 여러 번 세는 증폭을 막는다
        fat = self._gather(locations, budget)
        self.fat = struct.unpack(f"<{len(fat) // 4}I", fat)
        directory = self._gather(self._chain(first_dir, self.fat, self.count), budget)
        entries = [self._entry(directory[i:i + 128]) for i in range(0, len(directory) - 127, 128)]
        if not entries or entries[0][1] != 5:
            raise Stop("ole_malformed")
        root = entries[0]
        self.mini = self._regular(root[5], root[6], budget) if root[6] else b""
        minifat = self._gather(self._chain(first_mini, self.fat, self.count), budget) if first_mini != _END else b""
        self.minifat = struct.unpack(f"<{len(minifat) // 4}I", minifat)
        self.streams = {}
        seen = set()
        stack = [(root[4], "", 0)]
        while stack:
            index, prefix, depth = stack.pop()
            if index == _FREE:
                continue
            if index in seen or index >= len(entries) or depth > 32:
                raise Stop("ole_malformed")
            seen.add(index)
            name, kind, left, right, child, start, size = entries[index]
            stack += [(left, prefix, depth), (right, prefix, depth)]
            if kind == 1:
                stack.append((child, prefix + name + "/", depth + 1))
            elif kind == 2:
                self.streams[prefix + name] = (start, size)

    def _sector(self, number):
        offset = (number + 1) * self.size
        return self.data[offset:offset + self.size].ljust(self.size, b"\0")

    def _entry(self, raw):
        length, kind = struct.unpack_from("<HB", raw, 64)
        name = raw[:max(0, min(length, 64) - 2)].decode("utf-16-le", "replace")
        left, right, child = struct.unpack_from("<3I", raw, 68)
        start, size = struct.unpack_from("<IQ", raw, 116)
        return name, kind, left, right, child, start, size & 0xFFFFFFFF if self.size == 512 else size

    def _chain(self, start, table, bound, limit=None):
        """섹터 번호 사슬. bound 이상(파일 밖)·순환은 거부하고, limit이 있으면 필요한 섹터까지만 따라간 뒤
        그다음 값이 사슬 끝(ENDOFCHAIN)인지 확인한다."""
        chain, seen = [], set()
        while start != _END and (limit is None or len(chain) < limit):
            if start >= bound or start >= len(table) or start in seen:
                raise Stop("ole_malformed")
            seen.add(start)
            chain.append(start)
            start = table[start]
        if limit is not None and len(chain) == limit and start != _END:
            raise Stop("ole_malformed")  # 선언 크기보다 사슬이 길다
        return chain

    def _gather(self, chain, budget):
        budget.take(len(chain) * self.size)  # 모으기 전에 센다
        return b"".join(self._sector(s) for s in chain)

    def _regular(self, start, size, budget):
        if size > len(self.data):  # 선언 크기가 파일보다 크면 읽기 전에 거부
            raise Stop("ole_malformed")
        budget.take(size)
        data = b"".join(self._sector(s) for s in self._chain(start, self.fat, self.count, -(-size // self.size)))
        if size > len(data):
            raise Stop("ole_malformed")
        return data[:size]

    def read(self, path, budget):
        start, size = self.streams[path]
        if size > base.ENTRY_LIMIT:
            raise Stop("entry_size_limit")
        if size >= self.cutoff:
            return self._regular(start, size, budget)
        if size > len(self.mini):
            raise Stop("ole_malformed")
        budget.take(size)
        chain = self._chain(start, self.minifat, len(self.mini) // 64, -(-size // 64))
        data = b"".join(self.mini[s * 64:s * 64 + 64] for s in chain)
        if size > len(data):
            raise Stop("ole_malformed")
        return data[:size]


def ole_format(cfb):
    names = set(cfb.streams)
    if "FileHeader" in names:
        return "hwp"
    if "EncryptedPackage" in names:
        return "ooxml_encrypted"
    for stream, kind in (("WordDocument", "doc"), ("Workbook", "xls"), ("Book", "xls"), ("PowerPoint Document", "ppt")):
        if stream in names:
            return kind
    return "ole"


# --- HWP 5.x ----------------------------------------------------------------

BIN_DATA, BORDER_FILL, PARA_SHAPE, PARA_HEADER, PARA_TEXT, CTRL_HEADER, LIST_HEADER, TABLE, PICTURE = (
    18, 20, 25, 66, 67, 71, 72, 77, 85)
_PROTECTED = 0x516  # FileHeader 비트 1·2·4·8·10: 암호·배포용·DRM·공인인증서 보호
_EXTENDED = {1, 2, 3, 11, 12, 14, 15, 16, 17, 18, 21, 22, 23}
_INLINE = {4, 5, 6, 7, 8, 9, 19, 20}
_CONTAINERS = {b"gso ": "shape", b"head": "header", b"foot": "footer", b"fn  ": "footnote", b"en  ": "endnote"}
_TRIVIA = r"(?:[ \t\r\n]|//[^\r\n  ]*(?:\r\n?|\n|\Z)|/\*(?:[^*]|\*(?!/))*\*/)*"
_EMPTY_EVENTS = re.compile(r"\A" + _TRIVIA + r"(?:function[ \t\r\n]+OnDocument_[A-Za-z0-9_]+[ \t\r\n]*\([ \t\r\n]*\)"
                           + _TRIVIA + r"\{" + _TRIVIA + r"\}" + _TRIVIA + r")*\Z")
_ALIASES = "varDocuments=XHwpDocuments;varDocument=Documents.Active_XHwpDocument;"


def read_hwp(cfb, doc, budget):
    header = cfb.read("FileHeader", budget)
    if len(header) < 40 or not header.startswith(b"HWP Document File"):
        raise Stop("hwp_malformed")
    if header[35] != 5:
        raise Stop("hwp_version", "unsupported")
    flags = int.from_bytes(header[36:40], "little")
    if flags & _PROTECTED:
        raise Stop("hwp_protected", "encrypted")
    compressed = bool(flags & 1)
    if any(part.lower() in ("macros", "vba", "_vba_project_cur") for path in cfb.streams for part in path.split("/")):
        doc.flags.add("macro")
    if flags & 0x8 or _script_active(cfb, compressed, budget):
        doc.flags.add("active_script")
    auto, binaries = set(), []
    if "DocInfo" in cfb.streams:
        info = _records(_inflate(cfb.read("DocInfo", budget), compressed, budget))
        shapes = [body for tag, _, body in info if tag == PARA_SHAPE]
        auto = {index for index, body in enumerate(shapes) if len(body) >= 4
                and (int.from_bytes(body[:4], "little") >> 23) & 3 in (1, 2)}
        binaries = [_bin_entry(body) for tag, _, body in info if tag == BIN_DATA]
        fills = [_fill_image(body) for tag, _, body in info if tag == BORDER_FILL]
    doc.media = {"cfb": cfb, "budget": budget, "compressed": compressed, "binaries": binaries,
                 "fills": fills if "DocInfo" in cfb.streams else [], "seen": set(), "hidden": set()}
    sections = sorted((int(m[1]), m[0]) for p in cfb.streams if (m := re.fullmatch(r"BodyText/Section(\d{1,4})", p)))
    if not sections:
        raise Stop("hwp_no_section")
    left = base.MAX_RECORDS
    for number, (_, path) in enumerate(sections, 1):
        doc.check_time()
        doc.stats["sections"] += 1
        doc.reset()  # 구역이 바뀌면 앞 구역의 번호를 물려주지 않는다
        ordinal = 0
        records = _records(_inflate(cfb.read(path, budget), compressed, budget), left)
        left -= len(records)
        for node in _tree(records):
            if node[0] != PARA_HEADER:
                continue
            ordinal += 1
            location = {"section": number, "paragraph": ordinal}
            shape = struct.unpack_from("<H", node[2], 8)[0] if len(node[2]) >= 10 else None
            page_break = len(node[2]) >= 12 and node[2][11] & 0x04  # 문단 머리 "쪽 나누기"
            doc.add("paragraph", _text(node), location, auto=shape in auto, **({"page_break": True} if page_break else {}))
            _controls(node, location, doc)
    # 그림으로 채운 사각형 등 위치를 잇지 못한 그림은 문서 끝에 "위치 미상"으로 표시만 한다(보이는 영역을 몰라 읽지 않음).
    # 숨은 설명 안에서만 쓴 그림은 화면에 없으므로 표시하지 않는다.
    seen = {name.lower() for name in doc.media["seen"] if name}
    doc.reset()  # 문서 끝 그림이 마지막 문단의 번호·서식 구간을 물려받지 않게
    for index, entry in enumerate(binaries, 1):
        if (entry and entry[0] & 0xF == 1 and index not in doc.media["hidden"]
                and f"BinData/BIN{entry[1]:04X}.{entry[2]}".lower() not in seen):
            _picture(doc, {"unplaced": True}, index, None, "unplaced")  # 종류 2(OLE 저장소)는 그림이 아니다


def _inflate(raw, compressed, budget):
    """압축 스트림을 풀며 전체 예산과 스트림 하나의 상한을 함께 지키고, DEFLATE가 제대로 끝났는지 본다."""
    if not compressed:
        return raw
    inflater = zlib.decompressobj(-15)
    out = bytearray()
    try:
        while raw:
            chunk = inflater.decompress(raw, 1 << 20)
            budget.take(len(chunk))
            out += chunk
            if len(out) > base.ENTRY_LIMIT:
                raise Stop("entry_size_limit")
            raw = inflater.unconsumed_tail
            if not chunk:
                break
        tail = inflater.flush()
    except zlib.error:
        raise Stop("hwp_malformed") from None
    budget.take(len(tail))
    if not inflater.eof:
        raise Stop("hwp_malformed")  # 압축 스트림이 중간에서 끊겼다
    return bytes(out + tail)


def _records(data, limit=None):
    """레코드 목록. 문서 전체 레코드 수 상한(limit)을 넘으면 멈춘다(크기 0 레코드 반복 방어)."""
    limit = base.MAX_RECORDS if limit is None else limit
    records, i = [], 0
    while i + 4 <= len(data):
        if len(records) >= limit:
            raise Stop("record_limit")
        head = int.from_bytes(data[i:i + 4], "little")
        i += 4
        tag, level, size = head & 0x3FF, (head >> 10) & 0x3FF, head >> 20
        if size == 0xFFF:
            if i + 4 > len(data):
                raise Stop("hwp_malformed")
            size = int.from_bytes(data[i:i + 4], "little")
            i += 4
        if i + size > len(data) or level > 128:
            raise Stop("hwp_malformed")
        records.append((tag, level, data[i:i + size]))
        i += size
    if i != len(data):
        raise Stop("hwp_malformed")  # 마지막 레코드 머리가 잘렸다
    return records


def _tree(records):
    """레벨 값으로 레코드 나무를 만든다. 노드는 [tag, level, body, children]."""
    root = [None, -1, b"", []]
    stack = [root]
    for tag, level, body in records:
        node = [tag, level, body, []]
        while stack[-1][1] >= level:
            stack.pop()
        stack[-1][3].append(node)
        stack.append(node)
    return root[3]


def _text(paragraph):
    body = next((child[2] for child in paragraph[3] if child[0] == PARA_TEXT), b"")
    out, i = bytearray(), 0
    while i + 1 < len(body):
        code = body[i] | body[i + 1] << 8
        if code < 32:
            if code in _EXTENDED or code in _INLINE:  # 8글자 크기 컨트롤(표·탭 등)
                if code == 9:
                    out += "\t".encode("utf-16-le")
                i += 16
                continue
            out += {10: "\n", 24: "-", 30: " ", 31: " "}.get(code, "").encode("utf-16-le")
        else:
            out += body[i:i + 2]
        i += 2
    return out.decode("utf-16-le", "replace")


def _controls(paragraph, anchor, doc, counts=None):
    counts = Counter() if counts is None else counts  # 한 문단(칸) 안 같은 종류 컨테이너 순번
    for child in paragraph[3]:
        if child[0] != CTRL_HEADER or len(child[2]) < 4:
            continue
        control = bytes(reversed(child[2][:4]))
        if control == b"tcmt":  # 숨은 설명은 화면에 보이지 않는다: 그 안 그림은 위치 미상으로도 되살리지 않는다
            (doc.media or {}).setdefault("hidden", set()).update(
                struct.unpack_from("<H", node[2], 71)[0] for node in _walk(child) if node[0] == PICTURE and len(node[2]) >= 73)
        elif control == b"tbl ":
            _table(child, anchor, doc)
        else:
            container = _CONTAINERS.get(control, control.decode("latin-1").strip())
            counts[container] += 1
            _lists(child, {**anchor, "container": container, "container_index": counts[container]}, doc)
            image = _find(child, PICTURE)
            if image is not None and len(image[2]) >= 73:  # 그림 개체: BinData 순번은 71바이트 위치
                size = struct.unpack_from("<2I", child[2], 16) if len(child[2]) >= 24 else None
                _picture(doc, anchor, struct.unpack_from("<H", image[2], 71)[0], size, _cropped(image[2]))


def _cropped(body):
    """그림 개체를 잘라 냈으면 "cropped". 자르기 사각형(44바이트)이 원본 크기(82바이트) 전체와 같을 때만 전체가 보인다.
    원본 크기가 없는 옛 형식은 확정할 수 없어 잘린 것으로 본다."""
    if len(body) < 90:
        return "cropped"
    crop, original = struct.unpack_from("<4i", body, 44), struct.unpack_from("<2i", body, 82)
    return None if crop == (0, 0, *original) else "cropped"


def _walk(node):
    for child in node[3]:
        yield child
        yield from _walk(child)


def _find(node, tag):
    """그리기 개체의 모양 레코드 아래에서만 찾는다. 글상자 등 글 내용(리스트·문단) 아래로는 내려가지 않는다:
    그 안의 그림은 그 문단을 읽을 때 자기 위치로 따로 다루고, 숨은 설명(tcmt) 안의 그림을 바깥 그림으로 잡지 않는다."""
    for child in node[3]:
        if child[0] == tag:
            return child
        if child[0] in (LIST_HEADER, PARA_HEADER):
            continue
        found = _find(child, tag)
        if found is not None:
            return found
    return None


def _bin_entry(body):
    """DocInfo BIN_DATA: (속성, BinData 번호, 확장자). 외부 연결 그림은 None."""
    if len(body) < 6 or int.from_bytes(body[:2], "little") & 0xF not in (1, 2):
        return None
    prop, number, length = struct.unpack_from("<3H", body, 0)
    return prop, number, body[6:6 + 2 * length].decode("utf-16-le", "replace")


def _fill_image(body):
    """DocInfo BORDER_FILL에서 배경 그림의 BIN_DATA 순번. 테두리(32바이트) 뒤 채우기 종류 비트:
    1 단색(12바이트), 4 그러데이션(12바이트 + 색 수에 따른 위치·색), 2 그림(종류·밝기·대비·효과 4바이트 뒤 순번)."""
    if len(body) < 36:
        return None
    kind, at = int.from_bytes(body[32:36], "little"), 36
    if kind & 1:
        at += 12
    if kind & 4:
        if len(body) < at + 12:
            return None
        count = max(0, struct.unpack_from("<h", body, at + 10)[0])
        at += 12 + (4 * count if count > 2 else 0) + 4 * count
    if kind & 2 and len(body) >= at + 6:
        return struct.unpack_from("<H", body, at + 4)[0], body[at]  # (BIN_DATA 순번, 채우기 방식 5 = 크기에 맞추어)
    return None


def _picture(doc, anchor, reference, size, hidden=None):
    """그림 개체의 BinData를 꺼내(압축 속성에 따라 풀어) 공통 그림 판독으로 넘긴다. 바이트는 읽기로 정했을 때만 푼다."""
    media = doc.media or {}
    binaries = media.get("binaries", [])
    entry = binaries[reference - 1] if 0 < reference <= len(binaries) else None
    name = None
    if entry:
        wanted = f"BinData/BIN{entry[1]:04X}.{entry[2]}".lower()
        name = next((stream for stream in media["cfb"].streams if stream.lower() == wanted), None)
        media["seen"].add(name)

    def load():
        if not name:
            return None
        mode = (entry[0] >> 4) & 3  # 0: 문서 설정을 따름, 1: 압축, 2: 비압축
        budget = media["budget"].pictures()  # 그림은 본문과 다른 예산: 그림 때문에 뒤 본문이 잘리지 않는다
        try:
            return _inflate(media["cfb"].read(name, budget), mode == 1 or (mode == 0 and media["compressed"]), budget)
        except Stop as error:
            if error.reason == "timeout":
                raise
            return None  # 그림 하나가 깨지거나 그림 예산을 넘겨도 본문 판독은 계속한다

    return pdf.picture(doc, anchor, name or f"BIN#{reference}", load, base.hwp_size(*size) if size else None, hidden)


def _lists(node, anchor, doc):
    count = 0
    for child in node[3]:
        if child[0] == PARA_HEADER:
            count += 1
            location = {**anchor, "container_paragraph": count}
            doc.add("paragraph", _text(child), location, track=False)
            _controls(child, location, doc)
        elif child[0] != LIST_HEADER:
            _lists(child, anchor, doc)  # 그리기 개체는 한 단계 아래에 글상자를 둔다


def _table(control, anchor, doc):
    doc.tables += 1
    number = doc.tables
    cells, caption, seen_table, backgrounds = [], [], False, []
    for child in control[3]:
        if child[0] == TABLE:
            seen_table = True
        elif child[0] == LIST_HEADER and not seen_table:
            cells.append((None, caption))  # TABLE 레코드 앞의 리스트는 표 캡션이다
            backgrounds.append(None)
        elif child[0] == LIST_HEADER:
            col, row, col_span, row_span = struct.unpack_from("<4H", child[2], 8) if len(child[2]) >= 16 else (None,) * 4
            fill = struct.unpack_from("<H", child[2], 32)[0] if len(child[2]) >= 34 else 0  # 칸 테두리/배경 번호
            fills = (doc.media or {}).get("fills", [])
            backgrounds.append(fills[fill - 1] if 0 < fill <= len(fills) else None)
            cells.append(({**anchor, "table": number, "row": None if row is None else row + 1,
                           "col": None if col is None else col + 1, "row_span": row_span, "col_span": col_span}, []))
        elif child[0] == PARA_HEADER and cells:
            cells[-1][1].append(child)
    for index, paragraph in enumerate(caption, 1):
        location = {**anchor, "table": number, "container": "caption", "container_paragraph": index}
        doc.add("paragraph", _text(paragraph), location, track=False)
    box_heading(doc, [(loc["row"], loc["col"], "\n".join(line for line in (_text(p).strip() for p in paras) if line))
                      for loc, paras in cells if loc is not None])
    for (location, paragraphs), background in zip(cells, backgrounds):
        if location is None:
            continue
        text = "\n".join(line for line in (_text(p).strip() for p in paragraphs) if line)
        doc.stats["table_cells"] += 1
        if not text:
            doc.stats["empty_table_cells"] += 1
        doc.add("table_cell", text, location, track=False)
        if background:  # 칸 배경을 그림으로 채운 경우(도면·안내 그림 등). "크기에 맞추어"가 아니면 일부만 보일 수 있다
            _picture(doc, location, background[0], None, None if background[1] == 5 else "fill_mode")
        counts = Counter()  # 칸 안 여러 문단의 각주·글상자는 칸 단위로 센다
        for paragraph in paragraphs:
            _controls(paragraph, location, doc, counts)


def _script_active(cfb, compressed, budget):
    """Scripts 저장소가 한글 기본 빈 서식(별칭·빈 OnDocument_ 함수)만 담는지 본다."""
    for path in cfb.streams:
        if not path.startswith("Scripts/"):
            continue
        leaf = path[len("Scripts/"):]
        if leaf not in ("JScriptVersion", "DefaultJScript"):
            return True
        data = _inflate(cfb.read(path, budget), compressed, budget)
        if leaf == "JScriptVersion":
            if len(data) != 8:
                return True
            continue
        fields, i = [], 0
        for _ in range(4):
            length = int.from_bytes(data[i:i + 4], "little", signed=True) if i + 4 <= len(data) else -1
            i += 4
            if length < 0 or i + 2 * length > len(data):
                return True
            try:
                fields.append(data[i:i + 2 * length].decode("utf-16-le"))
            except UnicodeDecodeError:
                return True
            i += 2 * length
        aliases, source, pre, post = fields
        aliases = re.sub(r"[ \t\r\n]", "", aliases)
        if (data[i:] != b"\xff\xff\xff\xff" or aliases not in ("", _ALIASES) or not _EMPTY_EVENTS.match(source)
                or not re.fullmatch(_TRIVIA, pre) or not re.fullmatch(_TRIVIA, post)):
            return True
    return False
