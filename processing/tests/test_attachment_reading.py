import contextlib
import fcntl
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from unittest import mock

from processing import reading
from processing.reading import base, batch, hwp, pdf, read_attachment, read_isolated
from processing.reading.base import boundary, form_signals, numbering
from processing.reading.office import ALIASES

ROOT = Path(__file__).resolve().parents[2]


def _private():
    """비공개 자료 폴더. worktree에는 data/private가 없으므로 git 공용 디렉터리로 메인 체크아웃을 찾는다."""
    local = ROOT / "data/private"
    if (local / "attachments-reference-20261204").is_dir():
        return local
    try:
        common = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"],
                                capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return local
    return (ROOT / common).resolve().parent / "data/private" if common else local


PRIVATE = _private()
if not os.environ.get("TESSDATA_PREFIX") and (PRIVATE / "tessdata/kor.traineddata").is_file():
    os.environ["TESSDATA_PREFIX"] = str(PRIVATE / "tessdata")  # worktree에서도 메인 체크아웃의 OCR 모델로 시험한다
REFERENCE = Path(os.environ.get("MYAI_ATTACHMENT_REFERENCE_DIR") or PRIVATE / "attachments-reference-20261204")
COLLECTED = PRIVATE / "attachments-20261205/files"
if not REFERENCE.is_dir():
    print(f"대조 원본 시험을 건너뜁니다: {REFERENCE} 없음(MYAI_ATTACHMENT_REFERENCE_DIR로 지정)", file=sys.stderr)
TOOLS = all(shutil.which(tool) for tool in ("pdfinfo", "pdftotext", "pdftoppm"))
OCR = bool(shutil.which("tesseract") and pdf.tessdata())  # 모델은 메인 체크아웃에서 찾아도 도구가 없을 수 있다

HS = ('xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
      'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"')
HH = 'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"'


def _p(text, pr="0", inner=""):
    return f'<hp:p paraPrIDRef="{pr}"><hp:run><hp:t>{text}</hp:t>{inner}</hp:run></hp:p>'


def _table(rows):
    body = "".join("<hp:tr>" + "".join(
        f'<hp:tc><hp:subList>{_p(text)}</hp:subList><hp:cellAddr colAddr="{c}" rowAddr="{r}"/>'
        f'<hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc>' for c, text in enumerate(row)) + "</hp:tr>"
        for r, row in enumerate(rows))
    return f"<hp:tbl>{body}</hp:tbl>"


SECTION = (f"<hs:sec {HS}>"
           + _p("", inner="<hp:ctrl><hp:header><hp:subList>" + _p("머리말 글") + "</hp:subList></hp:header>"
                         "<hp:hiddenComment><hp:subList>" + _p("숨은 설명") + "</hp:subList></hp:hiddenComment></hp:ctrl>")
           + _p("1. 목적") + _p("○ 설명")
           + _p("4. 제출서류") + _p("", inner=_table([["구분", "제출서류"], ["공통", "· 신청서 1부"], ["", ""]]))
           + _p("가. 세부<hp:tab/>내용") + _p("자동 번호 문단", pr="7") + "</hs:sec>")
HEADER = (f'<hh:head {HH}><hh:paraProperties><hh:paraPr id="7"><hh:heading type="NUMBER" idRef="1" level="0"/>'
          '</hh:paraPr></hh:paraProperties></hh:head>')


def _zip(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return buffer.getvalue()


def _hwpx(section=SECTION, extra=None):
    return _zip({"mimetype": "application/hwp+zip", "Contents/header.xml": HEADER,
                 "Contents/section0.xml": section, **(extra or {})})


# --- 시험용 최소 CFB·HWP 작성기 ---------------------------------------------

_END, _FREE = 0xFFFFFFFE, 0xFFFFFFFF


def _cfb(streams):
    """v3(512바이트 섹터) CFB. 4096바이트 미만 스트림은 미니 스트림에 둔다."""
    entries, index = [["Root Entry", 5, [], _END, 0]], {"": 0}
    for path in streams:
        parts = path.split("/")
        for depth in range(1, len(parts) + 1):
            key = "/".join(parts[:depth])
            if key not in index:
                index[key] = len(entries)
                entries.append([parts[depth - 1], 2 if depth == len(parts) else 1, [], _END, 0])
                entries[index["/".join(parts[:depth - 1])]][2].append(index[key])
    mini, minifat, large = bytearray(), [], []
    for path, data in streams.items():
        entry = entries[index[path]]
        entry[4] = len(data)
        if len(data) < 4096:
            count = max(1, -(-len(data) // 64))
            entry[3] = len(mini) // 64
            minifat += [entry[3] + k + 1 for k in range(count - 1)] + [_END]
            mini += data.ljust(count * 64, b"\0")
        else:
            large.append((entry, data))
    sectors, fat = [b""], [0xFFFFFFFD]  # 0번 섹터는 FAT 자리

    def place(data):
        count = max(1, -(-len(data) // 512))
        first = len(sectors)
        for k in range(count):
            sectors.append(data[k * 512:(k + 1) * 512].ljust(512, b"\0"))
            fat.append(first + k + 1 if k < count - 1 else _END)
        return first

    first_dir = place(b"\0" * (128 * len(entries)))
    first_minifat = place(struct.pack(f"<{len(minifat)}I", *minifat)) if minifat else _END
    if mini:
        entries[0][3], entries[0][4] = place(bytes(mini)), len(mini)
    for entry, data in large:
        entry[3] = place(data)
    directory = bytearray()
    for name, kind, children, start, size in entries:
        child = children[0] if children else _FREE
        raw = name.encode("utf-16-le") + b"\0\0"
        directory += raw.ljust(64, b"\0") + struct.pack("<HBB3I", len(raw), kind, 1, _FREE, _FREE, child)
        directory += b"\0" * 36 + struct.pack("<IQ", start, size)
    for siblings in (e[2] for e in entries):  # 형제는 오른쪽 연결로 잇는다
        for left, right in zip(siblings, siblings[1:]):
            struct.pack_into("<I", directory, left * 128 + 72, right)
    for k in range(len(entries) * 128 // 512 + (1 if len(entries) * 128 % 512 else 0)):
        sectors[first_dir + k] = bytes(directory[k * 512:(k + 1) * 512]).ljust(512, b"\0")
    sectors[0] = struct.pack(f"<{len(fat)}I", *fat).ljust(512, b"\xff")
    header = (bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 16 + struct.pack("<5H", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
              + struct.pack("<9I", 0, 1, first_dir, 0, 4096, first_minifat, 1 if minifat else 0, _END, 0)
              + struct.pack("<109I", 0, *([_FREE] * 108)))
    return header + b"".join(sectors)


def _record(tag, level, body):
    return struct.pack("<I", tag | level << 10 | min(len(body), 0xFFF) << 20) + (
        struct.pack("<I", len(body)) if len(body) >= 0xFFF else b"") + body


def _para(level, text, shape=0, table=False):
    text_body = (struct.pack("<H", 11) + b" lbt" + b"\0" * 8 + struct.pack("<H", 11) if table else b"")
    tab = struct.pack("<H", 9) + b"\0" * 12 + struct.pack("<H", 9)  # 탭은 8글자 크기 인라인 컨트롤
    text_body += b"".join(tab if char == "\t" else char.encode("utf-16-le") for char in text) + b"\r\0"
    return (_record(66, level, b"\0" * 8 + struct.pack("<H", shape) + b"\0" * 12)
            + _record(67, level + 1, text_body))


def _cell(col, row, text, fill=0):
    # LIST_HEADER(8) + 칸 주소·병합(8) + 너비·높이·여백(16) + 테두리/배경 번호(2)
    return (_record(72, 2, struct.pack("<hHI4H", 1, 0, 0, col, row, 1, 1) + b"\0" * 16 + struct.pack("<H", fill)
                    + b"\0" * 2) + _para(2, text))


def _deflate(data):
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    return packer.compress(data) + packer.flush()


def _hwp(flags=1, version=5, scripts=None, caption=None, cut=0, tail=b"", picture=None, place="object", crop=False):
    header = b"HWP Document File".ljust(32, b"\0") + bytes([0, 0, 1, version]) + struct.pack("<I", flags)
    control = _record(71, 1, b" lbt" + b"\0" * 40)
    if caption:  # 캡션 리스트는 TABLE 레코드 앞에 온다
        control += _record(72, 2, struct.pack("<hHI", 1, 0, 0) + b"\0" * 8) + _para(2, caption)
    section = (_para(0, "4. 열람 기간: 2026. 11. 28.")
               + _para(0, "", table=True) + control + _record(77, 2, b"\0" * 4 + struct.pack("<HH", 1, 2))
               + _cell(0, 0, "구분", fill=1 if picture and place == "cell" else 0) + _cell(1, 0, "· 응시원서 1부")
               + _para(0, "가. 세부\t사항") + _para(0, "자동 번호", shape=1))
    # SHAPE_COMPONENT_PICTURE: 자르기 사각형(44), BinData 순번(71), 원본 크기(82). 자르지 않았으면 자르기 = (0, 0, 원본)
    image = (b"\0" * 44 + struct.pack("<4i", 0, 0, 100, 100 if crop else 200) + b"\0" * 11 + struct.pack("<H", 1)
             + b"\0" * 9 + struct.pack("<2i", 100, 200) + b"\0")
    if picture and place == "object":  # 그림 개체: CTRL_HEADER(gso, 너비·높이) > SHAPE_COMPONENT > SHAPE_COMPONENT_PICTURE
        section += (_para(0, "위치도") + _record(71, 1, b" osg" + b"\0" * 12 + struct.pack("<2I", 14400, 7200) + b"\0" * 20)
                    + _record(76, 2, b"\0" * 8) + _record(85, 3, image))
    if picture and place == "hidden":  # 숨은 설명(tcmt) 안에만 둔 그림
        section += _para(0, "숨은 설명") + _record(71, 1, b"tmct" + b"\0" * 12) + _record(76, 2, b"\0" * 8) + _record(85, 3, image)
    if picture and place == "textbox_hidden":  # 그리기 개체(글상자) 안 문단의 숨은 설명 안에 둔 그림
        section += (_para(0, "글상자") + _record(71, 1, b" osg" + b"\0" * 12 + struct.pack("<2I", 14400, 7200) + b"\0" * 20)
                    + _record(76, 2, b"\0" * 8) + _record(72, 3, b"\0" * 8) + _para(3, "상자 안 글")
                    + _record(71, 4, b"tmct" + b"\0" * 12) + _record(76, 5, b"\0" * 8) + _record(85, 6, image))
    doc_info = _record(25, 1, struct.pack("<I", 0) + b"\0" * 40) + _record(25, 1, struct.pack("<I", 2 << 23) + b"\0" * 40)
    if picture:  # BIN_DATA: 내장(1)·비압축(0x20), 번호 1, 확장자 png
        doc_info += _record(18, 1, struct.pack("<3H", 0x21, 1, 3) + "png".encode("utf-16-le"))
        # BORDER_FILL 1: 테두리(32) + 채우기 종류 2(그림) + 그림 종류·밝기·대비·효과(4) + BIN_DATA 순번 1
        doc_info += _record(20, 1, b"\0" * 32 + struct.pack("<I", 2) + bytes([5, 0, 0, 0]) + struct.pack("<H", 1) + b"\0")
    pack = _deflate if flags & 1 else (lambda data: data)
    body = pack(section + tail)
    streams = {"FileHeader": header.ljust(256, b"\0"), "DocInfo": pack(doc_info),
               "BodyText/Section0": body[:len(body) - cut]}
    for name, data in (scripts or {}).items():
        streams["Scripts/" + name] = _deflate(data)
    if picture:
        streams["BinData/BIN0001.png"] = picture
    return _cfb(streams)


def _hostile_ole():
    """FAT 섹터 중복(증폭), 파일보다 많은 FAT 개수, DIFAT 사슬 순환."""
    data = _hwp()
    count = (len(data) - 512) // 512
    duplicate = bytearray(data)
    struct.pack_into("<I", duplicate, 0x2C, 2)
    struct.pack_into("<2I", duplicate, 0x4C, 0, 0)
    excess = bytearray(data)
    struct.pack_into("<I", excess, 0x2C, count + 1)
    cycle = bytearray(data) + struct.pack("<128I", *([_FREE] * 127), count)  # 덧붙인 DIFAT 섹터가 자신을 가리킴
    struct.pack_into("<I", cycle, 0x2C, 2)  # FAT 위치가 더 필요해 DIFAT 사슬을 끝까지 따라가게 한다
    struct.pack_into("<2I", cycle, 0x44, count, 2)
    return [bytes(duplicate), bytes(excess), bytes(cycle), _outside("directory"), _outside("mini")]


def _long_directory(extra):
    """디렉터리 사슬 끝에 빈 섹터 extra개를 이어 붙인 OLE."""
    data = bytearray(_hwp())
    count = (len(data) - 512) // 512
    fat = list(struct.unpack_from("<128I", data, 512))
    last = struct.unpack_from("<I", data, 0x30)[0]
    while fat[last] != _END:
        last = fat[last]
    chain = list(range(count, count + extra))
    for sector, following in zip([last] + chain, chain + [_END]):
        fat[sector] = following
    struct.pack_into("<128I", data, 512, *fat)
    return bytes(data) + b"\0" * (512 * extra)


def _root_size(size):
    """루트 항목(미니 스트림)의 선언 크기만 바꾼 OLE."""
    data = bytearray(_hwp())
    first_dir = struct.unpack_from("<I", data, 0x30)[0]
    struct.pack_into("<Q", data, (first_dir + 1) * 512 + 120, size)
    return bytes(data)


def _outside(kind):
    """디렉터리(directory) 또는 루트 미니 스트림(mini) 사슬 끝을 파일 밖 섹터로 이은 OLE."""
    data = bytearray(_hwp())
    count = (len(data) - 512) // 512
    fat = list(struct.unpack_from("<128I", data, 512))
    first_dir = struct.unpack_from("<I", data, 0x30)[0]
    root = (first_dir + 1) * 512
    last = first_dir if kind == "directory" else struct.unpack_from("<I", data, root + 116)[0]
    while fat[last] != _END:
        last = fat[last]
    fat[last], fat[count + 20] = count + 20, _END  # FAT 표 안에는 있지만 파일 밖인 번호
    struct.pack_into("<128I", data, 512, *fat)
    if kind == "mini":  # 선언 크기를 한 섹터 늘려 파일 밖 섹터까지 따라가게 한다
        struct.pack_into("<Q", data, root + 120, struct.unpack_from("<Q", data, root + 120)[0] + 512)
    return bytes(data)


def _script_fields(source):
    fields = [ALIASES, source, "", ""]
    return b"".join(struct.pack("<i", len(f)) + f.encode("utf-16-le") for f in fields) + b"\xff\xff\xff\xff"


def _pdf(pages):
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        stream = "BT /F1 24 Tf 72 700 Td 30 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >>"
                       f" /Contents {len(objects)} 0 R >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    return out + f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def _two_column_pdf():
    """가로 A4에 왼쪽·오른쪽 단을 같은 높이로 나란히 둔 PDF(줄마다 두 단이 섞이기 쉬운 배치)."""
    left = ["1. Left section heading", "first left body line here", "second left body line here",
            "third left body line here", "a. left subitem words"]
    right = ["2. Right section heading", "first right body line here", "second right body line here",
             "third right body line here", "a. right subitem words"]
    def column(x, lines):
        return f"BT /F1 12 Tf {x} 540 Td 18 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    data = _pdf([[]]).replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 842 595]")
    stream = column(40, left) + " " + column(470, right)
    old = b"BT /F1 24 Tf 72 700 Td 30 TL  ET"
    data = data.replace(b"<< /Length %d >>" % len(old), b"<< /Length %d >>" % len(stream)).replace(old, stream.encode())
    return data  # xref 위치는 어긋나지만 poppler가 다시 찾는다


_HWPML_DTD = '<!DOCTYPE HWPML [\n\t<!ENTITY nbsp\t"&#160;">\n]>'


def _mp(text, shape="0", inner=""):
    return f'<P ParaShape="{shape}"><TEXT CharShape="0"><CHAR>{text}</CHAR>{inner}</TEXT></P>'


def _hwpml(body, doctype=_HWPML_DTD):
    """한글 XML(HWPML 2.x) 최소 문서. 실제 법제처 파일처럼 nbsp 내부 엔터티 DOCTYPE을 둔다."""
    return (f'<?xml version="1.0" encoding="utf-8"?>\n{doctype}\n<HWPML Version="2.1"><HEAD><MAPPINGTABLE>'
            '<PARASHAPELIST><PARASHAPE Id="0" HeadingType="None"/><PARASHAPE Id="7" HeadingType="Outline"/>'
            f'</PARASHAPELIST></MAPPINGTABLE></HEAD><BODY><SECTION Id="0">{body}</SECTION></BODY></HWPML>').encode()


def _landscape_pdf(stream):
    """가로 A4 한 쪽에 주어진 글자 명령을 넣은 PDF."""
    data = _pdf([[]]).replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 842 595]")
    old = b"BT /F1 24 Tf 72 700 Td 30 TL  ET"
    return data.replace(b"<< /Length %d >>" % len(old), b"<< /Length %d >>" % len(stream)).replace(old, stream.encode())


def _text_at(x, y, lines, size=12, leading=18):
    return f"BT /F1 {size} Tf {x} {y} Td {leading} TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET "


def _png(width=200, height=120, noise=False):
    """흰 바탕(noise면 압축되지 않는 잡음) PNG(표준 라이브러리만)."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\0" + (os.urandom(width * 3) if noise else b"\xff" * (width * 3)) for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


HC = 'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"'


def _hwpx_with_pictures(image):
    """본문 그림 개체 하나와 배경을 그림으로 채운 표 칸 하나가 든 HWPX."""
    header = (f'<hh:head {HH} {HC}><hh:borderFills><hh:borderFill id="5"><hc:fillBrush><hc:imgBrush mode="TOTAL">'
              '<hc:img binaryItemIDRef="image1"/></hc:imgBrush></hc:fillBrush></hh:borderFill></hh:borderFills></hh:head>')
    picture = (f'<hp:pic {HC}><hp:sz width="14400" height="7200"/><hp:imgClip left="0" top="0" right="10" bottom="5"/>'
               '<hp:imgDim dimwidth="10" dimheight="5"/><hc:img binaryItemIDRef="image1"/></hp:pic>')
    cell = ('<hp:tbl><hp:tr><hp:tc borderFillIDRef="5"><hp:subList>' + _p("도면") + '</hp:subList>'
            '<hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc></hp:tr></hp:tbl>')
    section = f"<hs:sec {HS}>" + _p("1. 위치", inner=picture) + _p("", inner=cell) + "</hs:sec>"
    manifest = ('<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest>'
                '<opf:item id="image1" href="BinData/image1.png" media-type="image/png"/></opf:manifest></opf:package>')
    return _zip({"mimetype": "application/hwp+zip", "Contents/header.xml": header, "Contents/content.hpf": manifest,
                 "Contents/section0.xml": section, "BinData/image1.png": image})


def _hwpx_pic(image, clip=(0, 0, 1000, 500), caption=None, hidden=False, label="1. 위치", body="2. 신청 기간"):
    """그림 개체 하나(자르기·캡션·숨은 설명 선택)와 뒤 본문 문단이 든 HWPX. imgDim은 1000×500(clip=None이면 둘 다 없음)."""
    crop = ""
    if clip:
        crop = ('<hp:imgClip left="{}" top="{}" right="{}" bottom="{}"/>'.format(*clip)
                + '<hp:imgDim dimwidth="1000" dimheight="500"/>')
    note = f"<hp:caption><hp:subList>{_p(caption)}</hp:subList></hp:caption>" if caption else ""
    picture = f'<hp:pic {HC}><hp:sz width="14400" height="7200"/>{crop}<hc:img binaryItemIDRef="image1"/>{note}</hp:pic>'
    if hidden:
        picture = f"<hp:ctrl><hp:hiddenComment><hp:subList>{_p('', inner=picture)}</hp:subList></hp:hiddenComment></hp:ctrl>"
    section = f"<hs:sec {HS}>" + _p(label, inner=picture) + _p(body) + "</hs:sec>"
    manifest = ('<opf:package xmlns:opf="http://www.idpf.org/2007/opf/"><opf:manifest>'
                '<opf:item id="image1" href="BinData/image1.png" media-type="image/png"/></opf:manifest></opf:package>')
    return _zip({"mimetype": "application/hwp+zip", "Contents/header.xml": HEADER, "Contents/content.hpf": manifest,
                 "Contents/section0.xml": section, "BinData/image1.png": image})


class ReadingCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def read(self, data, name="input.bin", **options):
        path = self.folder / name
        path.write_bytes(data)
        result = read_attachment(path, **options)
        self.assertEqual(path.read_bytes(), data)  # 원본 바이트는 바뀌지 않는다
        return result

    def block(self, result, text):
        return next(b for b in result["blocks"] if text in b["text"])


class NumberingTest(unittest.TestCase):
    def test_markers(self):
        cases = {"1. 목적": "1.", " 가. 일시": "가.", "(1) 항목": "(1)", "① 원": "①", "3.「응시원서」": "3.",
                 "2) 세부": "2)", "2026. 11. 28.": None, "12.31. 마감": None, "1명": None, "○ 설명": None}
        for text, marker in cases.items():
            self.assertEqual(numbering(text)[0], marker, text)
        self.assertEqual(numbering("5       채용일정 및 접수", bare=True)[0], "5")
        self.assertIsNone(numbering("5       채용일정 및 접수")[0])
        self.assertIsNone(numbering("1 Overview", bare=True)[0])

    def test_form_boundaries(self):
        for title in ("응시분야 관련 경험 및 경력소개서", "자  기  소  개  서", "[별지 제1호서식] 수탁신청서", "<서식 3>",
                      "별첨 4", "개인정보 수집·이용 동의서\n수집 항목"):
            self.assertTrue(boundary(title, None), title)
        for title in ("[별표 1]", "【붙임 2】", "붙임1", "[안성시 공고 제2026-3166호]", "안성시청소년상담복지센터 공고 제2026-12호"):
            self.assertTrue(boundary(title, None), title)
        for item in ("· 참가신청서 및 동의서 1부", "□ 참가신청서", "※ 신청서 제출", "서식은 누리집에서 받습니다", "",
                     "붙임 참조", "안성시 공고 제2026-3055호에 따라 모집한 참가자를 다음과 같이 안내합니다"):
            self.assertFalse(boundary(item, None), item)
        self.assertFalse(boundary("가. 참가신청서", "가."))
        # PDF -layout 줄: 넓은 공백으로 여러 칸이 섞인 표 행은 경계가 아니고, 글자를 띄운 제목은 경계다.
        self.assertFalse(boundary("운영 전문성          15       사업계획서", None, layout=True))
        self.assertFalse(boundary("별지   1. 지원서 1부.        2. 자격증 사본", None, layout=True))
        self.assertTrue(boundary("서       약           서", None, layout=True))

    def test_dates_abbreviations_and_table_numbers(self):
        for text in ("12. 17.(목) 19:00 안성맞춤아트홀", "9. 15. (화)", "25. 08. 11 (월)"):
            self.assertIsNone(numbering(text)[0], text)
        self.assertEqual(numbering("4. 1.5배 이내")[0], "4.")
        self.assertEqual(numbering("제3조(지원대상) 지원대상은")[0], "제3조")  # 조례·법률 조문 제목
        self.assertEqual(numbering("제3조의2 (특례)")[0], "제3조의2")
        self.assertIsNone(numbering("제3조에 따른 지원대상자는")[0])  # 다른 조를 인용하는 문장
        self.assertIsNone(numbering("제33조(채용비리 피해자 구제)에 따른 피해자 구제 조치 실시")[0])
        self.assertEqual(numbering("제8조(시행규칙)")[0], "제8조")
        self.assertIsNone(numbering("22      17       5      밤, 잣", bare=True)[0])  # 표 행
        self.assertIsNone(numbering("1          2", bare=True)[0])  # 사진 번호
        doc = base.Doc(time.monotonic() + 10)
        doc.add("line", "1   채용 개요", {}, bare=True)
        doc.add("line", "9   축제에 임하는 각오", {}, bare=True)  # 표의 연번은 이어지지 않는다
        doc.add("paragraph", "(사) 한국예총 안성지부 회장 귀하", {})
        self.assertEqual([(b["numbering"], b["outline"]) for b in doc.blocks],
                         [("1", ["1"]), (None, []), (None, [])])  # 기각한 번호 뒤는 앞 항을 물려받지 않는다

    def test_quoted_law_keeps_notice_item(self):
        """공고 항 안에 인용한 법령의 번호는 공고 항 번호를 덮어쓰지 않는다(수집 441b7770 1쪽 27줄 사례)."""
        doc = base.Doc(time.monotonic() + 10)
        for text in ("1. 채용개요", "2. 지원자격", "「공직선거법」제60조(선거운동을 할 수 없는 자)",
                     "1. 대한민국 국민이 아닌 자. 다만, 제15조제2항제3호에 따른 외국인은 그러하지 아니하다.",
                     "4. 「국가공무원법」 제2조(공무원의 구분)에 규정된 국가공무원",
                     "3. 다른 법령의 규정에 의하여 공무원의 신분을 가진 자", "3. 채용절차", "○ 서류전형"):
            doc.add("line", text, {"line": len(doc.blocks) + 1})
        got = [(b["numbering"], b["outline"], b.get("quoted", False)) for b in doc.blocks]
        preamble = base.Doc(time.monotonic() + 10)  # 공고 머리말의 근거 법령 문장은 인용 영역이 아니다
        for text in ("「작은도서관 진흥법」제3조 및 「안성시 작은도서관 운영 조례」제7조에 따라 운영기관을 모집합니다.",
                     "1. 위탁 개요", "가. 위탁대상"):
            preamble.add("paragraph", text, {})
        self.assertEqual([b["outline"] for b in preamble.blocks], [[], ["1."], ["1.", "가."]])
        # 긴 "3. 다른 법령의 …"은 공고 제3항인지 법령 호인지 몰라 귀속을 끊고, 짧은 "3. 채용절차"는 법령 번호(4 다음은 5)로
        # 설명되지 않아 공고 제3항으로 확정한다
        self.assertEqual(got, [("1.", ["1."], False), ("2.", ["2."], False), (None, ["2."], True),
                               ("1.", ["2."], True), ("4.", ["2."], True), ("3.", [], False),
                               ("3.", ["3."], False), (None, ["3."], False)])

    def test_ocr_confidence_and_table_serials(self):
        doc = base.Doc(time.monotonic() + 10)
        doc.add("ocr_line", "3. 신청 방법", {"line": 1}, confidence=40.0)  # 잘못 읽었을 수 있는 줄
        self.assertEqual((doc.blocks[-1]["numbering"], doc.blocks[-1]["outline"]), (None, []))
        doc.add("ocr_line", "1. 신청 방법", {"line": 2}, confidence=90.0)
        self.assertEqual(doc.blocks[-1]["outline"], ["1."])
        doc = base.Doc(time.monotonic() + 10)
        for text in ("9. 기타사항", "[첨부서류 3]", "2    음식점 주 메뉴", "3    증빙자료 첨부"):
            doc.add("line", text, {"line": len(doc.blocks) + 1}, bare=True)
        self.assertEqual([(b["numbering"], b["outline"]) for b in doc.blocks],
                         [("9.", ["9."]), (None, []), (None, []), (None, [])])  # 표 연번은 항 번호가 아니다

    def test_attachment_list_signature_and_form_sections(self):
        doc = base.Doc(time.monotonic() + 10)
        for text in ("3. 참여 이유", "2026.    .     .", "신청인 성명:     (서명 또는 인)",
                     "붙임  1. 축제장 내 자리배치 1부.", "2. 공동부담금 예상금액 1부.", "3. 위임장 1부.  끝.",
                     "1. 다음 공고 항목", "주민의견 제출서", "성명"):
            doc.add("paragraph", text, {"paragraph": len(doc.blocks) + 1})
        got = [(b["outline"], b.get("attachment_list", False), b.get("form")) for b in doc.blocks]
        self.assertEqual(got, [(["3."], False, None), ([], False, None), ([], False, None),  # 서명란·날짜 빈칸
                               ([], True, None), ([], True, None), ([], True, None),  # "붙임 1."~"끝." 목록
                               (["1."], False, None), ([], False, "주민의견제출서"), ([], False, "주민의견제출서")])
        self.assertEqual(form_signals(doc.blocks, {})["sections"],
                         [{"title": "주민의견제출서", "start": {"paragraph": 8}}])

    def test_document_lists_are_not_form_titles(self):
        doc = base.Doc(time.monotonic() + 10)
        for text in ("5. 제출서류", "응시원서, 자기소개서, 개인정보 수집 및 이용동의서", "6. 근무조건",
                     "네트워킹 데이「우리사이, 플러스+」참가신청서"):
            doc.add("paragraph", text, {"paragraph": len(doc.blocks) + 1})
        self.assertEqual([(b["outline"], b.get("form")) for b in doc.blocks],
                         [(["5."], None), (["5."], None), (["6."], None), ([], "네트워킹데이「우리사이,플러스+」참가신청서")])

    def test_hyphen_numbers_and_spaced_header_boxes(self):
        self.assertEqual(base.numbering("1-1. 법인 설립 목적"), ("1-1.", "N-N.", 1))
        self.assertEqual(base.numbering("3-2 독서문화프로그램"), ("3-2", "N-N.", 2))
        self.assertEqual(base.numbering("031-678-1234 문의"), (None, None, None))
        doc = base.Doc(time.monotonic() + 10)
        base.box_heading(doc, [(1, 1, "1"), (1, 2, ""), (1, 3, "공급대상")])  # 번호와 제목 사이 간격용 빈 칸
        doc.add("paragraph", "■ 단지명", {"paragraph": 1})
        base.box_heading(doc, [(1, 1, "2"), (1, 2, ""), (1, 3, "")])  # 번호만 있는 행은 머리글이 아니다
        doc.add("paragraph", "■ 공급위치", {"paragraph": 2})
        self.assertEqual([b["outline"] for b in doc.blocks], [["1"], ["1"]])

    def test_uncertain_positions_are_left_empty(self):
        def run(*lines):
            doc = base.Doc(time.monotonic() + 10)
            for line in lines:
                text, bare = (line[1:], True) if line.startswith("|") else (line, False)  # "|" = PDF 넓은 공백 줄
                doc.add("line" if bare else "paragraph", text, {"n": len(doc.blocks) + 1}, bare=bare)
            return doc
        short = run("2. 신청자격", "「예시법」제8조(대상)", "① 신청할 수 있는 사람", "1. 시민")
        self.assertEqual([(b["outline"], b.get("quoted", False)) for b in short.blocks[2:]], [(["2."], True)] * 2)
        reason = run("1. 계획", "「환경영향평가법」제13조, 같은 법 시행령 제13조 및 제15조", "가. 대상")
        self.assertEqual([(b["outline"], b.get("quoted", False)) for b in reason.blocks[1:]],
                         [(["1."], False), (["1.", "가."], False)])  # 줄이 바뀐 근거 문장은 인용 머리가 아니다
        long = run("2. 자격", "「국가공무원법」제33조(결격사유)", *["조문 내용 줄"] * 45)
        self.assertEqual((long.blocks[40]["outline"], long.blocks[40].get("quoted")), (["2."], True))
        # 끝을 확정 못 하면 그 뒤 줄들은 비우고, 법령 번호("3.")도 공고 항으로 쌓지 않는다
        long = run("2. 자격", "「국가공무원법」제33조(결격사유)", *["조문 내용 줄"] * 45, "3. 다른 법령의 규정에 의하여 공무원의 신분을 가진 자", "○ 비고")
        self.assertEqual([(b["outline"], b.get("quoted")) for b in long.blocks[41:]], [([], None)] * 8)
        boxes = base.Doc(time.monotonic() + 10)
        base.box_heading(boxes, [(1, 1, "1"), (1, 2, "모집 개요")])
        boxes.add("paragraph", "❍ 대상", {"n": 1})
        base.box_heading(boxes, [(1, 1, "3"), (1, 2, "접수 및 선정")])  # 원문에 2가 없다
        boxes.add("paragraph", "❍ 접수기간", {"n": 2})
        boxes.add("paragraph", "❍ 선정 발표", {"n": 3})
        self.assertEqual([b["outline"] for b in boxes.blocks], [["1"], [], []])  # 기각한 상자 뒤 줄들도 "1"을 물려받지 않는다
        self.assertFalse(base.box_heading(boxes, [(1, 1, "1"), (1, 2, "일반"), (1, 3, "5만 원")]))  # 표 행
        serials = run("4. 신청 방법", "|1   중앙도서관", "|2   시립도서관", "○ 접수처")
        self.assertEqual([b["outline"] for b in serials.blocks], [["4."], [], [], []])  # 표 연번에서 맥락을 끊는다
        annex = run("[붙임 1] 모집 공고문", "1. 사업개요", "가. 대상", "2. 신청자격")
        self.assertEqual([(b["outline"], b.get("attachment_list", False)) for b in annex.blocks],
                         [([], False), (["1."], False), (["1.", "가."], False), (["2."], False)])
        listing = run("4. 제출", "|붙임  1. 일정표 1부.", "|2. 안내문 1부.", "|1. 사업개요")
        self.assertEqual([(b["outline"], b.get("attachment_list", False)) for b in listing.blocks],
                         [(["4."], False), ([], True), ([], True), (["1."], False)])  # 이어지지 않는 번호에서 목록이 닫힌다
        unlisted = run("3. 제출", "|붙임  1. 일정표 1부.", "※ 일정은 바뀔 수 있음", "문의 031-000-0000")
        self.assertEqual([b["outline"] for b in unlisted.blocks], [["3."], [], [], []])  # 닫히지 않은 목록 뒤도 "3."이 아니다
        ocr = base.Doc(time.monotonic() + 10)
        for text, score in (("1. 개요", 90.0), ("2. 신청", 40.0), ("신청 기간 안내", 90.0), ("접수처 안내", 90.0)):
            ocr.add("ocr_line", text, {"line": len(ocr.blocks) + 1}, confidence=score)
        self.assertEqual([b["outline"] for b in ocr.blocks], [["1."], [], [], []])  # 저신뢰 번호 줄에서 끊는다
        form = run("참가신청서")
        form.reset()  # 구역이 바뀌었다
        form.add("paragraph", "1. 접수 기간", {"n": 2})
        self.assertIsNone(form.blocks[-1].get("form"))

    def test_title_check_is_linear(self):
        started = time.monotonic()
        self.assertIsNone(base._title("(" * 60_000 + "신청서"))  # 닫히지 않은 괄호가 이어진 긴 줄
        self.assertLess(time.monotonic() - started, 0.2)

    def test_form_signals(self):
        form = [{"text": "응  시  원  서\n인사위원장 귀하"}, {"text": "년   월   일 (서명)"}]
        self.assertTrue(form_signals(form, {"table_cells": 10, "empty_table_cells": 1})["likely_blank"])
        notice = [{"text": "참가자 모집 공고"}, {"text": "· 참가신청서 1부"}]
        self.assertFalse(form_signals(notice, {"table_cells": 4, "empty_table_cells": 2})["likely_blank"])
        second_line = [{"text": "- 2027년 장애인 평생교육 프로그램 -\n지방보조금 사업신청서\n사업명"}]
        self.assertEqual(form_signals(second_line, {"table_cells": 9, "empty_table_cells": 5})["title"], "지방보조금사업신청서")
        listed = [{"text": "2. 제출서류"}, {"text": "가. 참가신청서"}, {"text": "서명 서명"}]
        self.assertFalse(form_signals(listed, {"table_cells": 5, "empty_table_cells": 1})["likely_blank"])


class HwpxTest(ReadingCase):
    def test_blocks_locations_and_outline(self):
        result = self.read(_hwpx(), "공고.hwpx")
        self.assertEqual((result["format"], result["status"], result["flags"]), ("hwpx", "ok", []))
        first = self.block(result, "1. 목적")
        self.assertEqual((first["kind"], first["location"], first["numbering"], first["outline"]),
                         ("paragraph", {"section": 1, "paragraph": 2}, "1.", ["1."]))
        self.assertEqual(self.block(result, "○ 설명")["outline"], ["1."])
        cell = self.block(result, "신청서 1부")
        self.assertEqual(cell["kind"], "table_cell")
        self.assertEqual(cell["location"], {"section": 1, "paragraph": 5, "table": 1, "row": 2, "col": 2,
                                            "row_span": 1, "col_span": 1})
        self.assertEqual(cell["outline"], ["4."])
        self.assertEqual(self.block(result, "가. 세부")["text"], "가. 세부\t내용")
        self.assertEqual(self.block(result, "가. 세부")["outline"], ["4.", "가."])
        self.assertEqual(self.block(result, "머리말")["location"]["container"], "header")
        self.assertTrue(self.block(result, "자동 번호")["auto_number"])
        self.assertFalse(any("숨은 설명" in b["text"] for b in result["blocks"]))
        self.assertEqual((result["stats"]["table_cells"], result["stats"]["empty_table_cells"]), (6, 2))
        self.assertEqual(result["file"]["sha256"], hashlib.sha256(_hwpx()).hexdigest())

    def test_outline_resets_at_form_section_and_file_boundaries(self):
        """뒤에 붙은 서식·새 구역은 앞 공고의 번호를 물려받지 않는다(근거 위치 오연결 방지)."""
        section = (f"<hs:sec {HS}>" + _p("5. 제출서류") + _p("⑤ 기타") + _p("가. 참가신청서") + _p("□ 참가신청서")
                   + _p("응시분야 관련 경험 및 경력소개서") + _p("※ 서술해 주십시오") + _p("6. 다음")
                   + _p("", inner=_table([["개인정보 수집·이용 동의서"], ["수집 항목"]])) + _p("작성 안내") + "</hs:sec>")
        second = f"<hs:sec {HS}>" + _p("추가 안내") + "</hs:sec>"
        result = self.read(_hwpx(section=section, extra={"Contents/section1.xml": second}), "a.hwpx")
        outlines = {b["text"]: b["outline"] for b in result["blocks"]}
        self.assertEqual(outlines["가. 참가신청서"], ["5.", "⑤", "가."])  # 번호 붙은 목록 항목은 경계가 아님
        self.assertEqual(outlines["□ 참가신청서"], ["5.", "⑤", "가."])  # 글머리 항목도 경계가 아님
        for text in ("응시분야 관련 경험 및 경력소개서", "※ 서술해 주십시오", "개인정보 수집·이용 동의서", "수집 항목", "작성 안내"):
            self.assertEqual(outlines[text], [], text)
        self.assertEqual(outlines["6. 다음"], ["6."])
        self.assertEqual(self.block(result, "추가 안내")["location"]["section"], 2)
        self.assertEqual(outlines["추가 안내"], [])  # 새 구역
        self.assertEqual(self.read(_hwpx(), "b.hwpx")["blocks"][0]["outline"], [])  # 파일마다 새로 시작

    def test_notice_followed_by_forms_in_one_file(self):
        """공고문 뒤에 별표·붙임·다른 공고·서식이 한 파일에 이어져도 앞 항 번호를 물려주지 않는다."""
        section = (f"<hs:sec {HS}>" + _p("[안성시 공고 제2026-1호]") + _p("1. 신청 기간") + _p("가. 접수: 2026. 12. 1.")
                   + _p("4. 제출서류") + _p("※ 서류는 붙임 참조") + _p("[별표 1]") + _p("가. 평가 기준")
                   + _p("【붙임 2】") + _p("○ 작성 방법") + _p("안성시 공고 제2026-2호") + _p("○ 두 번째 공고 본문")
                   + _p("2. 다음") + _p("", inner=_table([["참가신청서", ""], ["성명", ""]])) + _p("본인은 신청합니다")
                   + "</hs:sec>")
        result = self.read(_hwpx(section=section), "공고와 서식.hwpx")
        outlines = {b["text"]: b["outline"] for b in result["blocks"]}
        self.assertEqual(outlines["가. 접수: 2026. 12. 1."], ["1.", "가."])
        self.assertEqual(outlines["※ 서류는 붙임 참조"], ["4."])  # 본문 속 "붙임"은 경계가 아니다
        self.assertEqual(outlines["가. 평가 기준"], ["가."])  # [별표 1] 뒤
        for text in ("○ 작성 방법", "○ 두 번째 공고 본문", "참가신청서", "성명", "본인은 신청합니다"):
            self.assertEqual(outlines[text], [], text)
        self.assertEqual(outlines["2. 다음"], ["2."])

    def test_dates_abbreviations_and_auto_numbers(self):
        section = (f"<hs:sec {HS}>" + _p("3. 행사 개요") + _p("가. 일시 및 장소") + _p("12. 17.(목) 19:00 안성맞춤아트홀")
                   + _p("○ 참가비 무료") + _p("(사) 한국예총 안성지부 회장 귀하")
                   + _p("1. 사업 개요") + _p("제출서류", pr="7") + _p("○ 신청서 1부") + "</hs:sec>")
        blocks = {b["text"]: b for b in self.read(_hwpx(section=section))["blocks"]}
        for text in ("12. 17.(목) 19:00 안성맞춤아트홀", "○ 참가비 무료"):
            self.assertEqual((blocks[text]["numbering"], blocks[text]["outline"]), (None, ["3.", "가."]), text)
        # 이어지지 않는 "(사)"는 번호가 아니고, 번호가 불확실한 독립 항목이라 앞 항을 물려받지 않는다.
        self.assertEqual((blocks["(사) 한국예총 안성지부 회장 귀하"]["numbering"],
                          blocks["(사) 한국예총 안성지부 회장 귀하"]["outline"]), (None, []))
        # 자동 번호 제목(화면상 "2.")과 그 아래는 앞 "1."을 물려받지 않는다.
        self.assertEqual((blocks["제출서류"]["auto_number"], blocks["제출서류"]["outline"]), (True, []))
        self.assertEqual(blocks["○ 신청서 1부"]["outline"], [])

    def test_auto_numbered_paragraph_without_text(self):
        """글자 없이 표만 든 자동 번호 문단도 앞 번호를 물려주지 않는다."""
        section = (f"<hs:sec {HS}>" + _p("1. 사업 개요") + _p("", pr="7", inner=_table([["구분", "내용"]]))
                   + "</hs:sec>")
        self.assertEqual(self.block(self.read(_hwpx(section=section)), "내용")["outline"], [])

    def test_header_boxes_page_breaks_and_cell_lines(self):
        section = (f"<hs:sec {HS}>" + _p("", inner=_table([["1", "채용개요"]])) + _p("가. 일시")
                   + _p("", inner=_table([["2", "응시자격"]])) + _p("나. 대상")
                   + '<hp:p paraPrIDRef="0" pageBreak="1"><hp:run><hp:t>새 쪽 문단</hp:t></hp:run></hp:p>'
                   + _p("", inner=_table([["① 신청서\n② 동의서"]])) + _p("QR코드를 통한 신청서 제출") + "</hs:sec>")
        result = self.read(_hwpx(section=section))
        self.assertEqual(self.block(result, "가. 일시")["outline"], ["1", "가."])  # 머리글 상자 번호
        self.assertEqual(self.block(result, "나. 대상")["outline"], ["2", "나."])
        self.assertTrue(self.block(result, "새 쪽 문단")["page_break"])
        self.assertEqual(self.block(result, "① 신청서")["line_numbering"], [[1, "①"], [2, "②"]])
        self.assertIn("qr_mentioned", result["flags"])
        self.assertEqual(result["stats"]["empty_table_cells"], 0)  # 빈 칸이 없어도 0을 적는다

    def test_pictures_are_marked_without_ocr_model(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_hwpx_with_pictures(_png()), "도면.hwpx")
        pictures = [b for b in result["blocks"] if b["kind"] == "picture"]
        self.assertEqual([(b["location"], b["binary"]) for b in pictures], [
            ({"section": 1, "paragraph": 1, "picture": 1}, "BinData/image1.png"),
            ({"section": 1, "paragraph": 2, "table": 1, "row": 1, "col": 1, "row_span": 1, "col_span": 1, "picture": 2},
             "BinData/image1.png")])
        self.assertEqual((pictures[0]["size_mm"], result["stats"]["pictures"]), ([50.8, 25.4], 2))
        self.assertIn("picture_text_unread", result["flags"])  # 그림 속 글자를 못 읽었다(사람 확인)

    def test_captions_and_container_index(self):
        table = _table([["구분", "금액"]]).replace(
            "<hp:tbl>", f"<hp:tbl><hp:caption><hp:subList>{_p('(단위: 천원)')}</hp:subList></hp:caption>", 1)
        notes = ("<hp:ctrl><hp:footNote><hp:subList>" + _p("각주 하나") + "</hp:subList></hp:footNote></hp:ctrl>"
                 "<hp:ctrl><hp:footNote><hp:subList>" + _p("각주 둘") + "</hp:subList></hp:footNote></hp:ctrl>")
        note = lambda text: ("<hp:ctrl><hp:footNote><hp:subList>" + _p(text)
                             + "</hp:subList></hp:footNote></hp:ctrl>")
        cell = ('<hp:tbl><hp:tr><hp:tc><hp:subList>' + _p("관련사업", inner=note("칸 각주 하나"))
                + _p("관련학과", inner=note("칸 각주 둘")) + '</hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/>'
                '<hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc></hp:tr></hp:tbl>')
        section = (f"<hs:sec {HS}>" + _p("", inner=table) + _p("본문", inner=notes) + _p("", inner=cell)
                   + "</hs:sec>")
        result = self.read(_hwpx(section=section))
        caption = self.block(result, "단위: 천원")
        self.assertEqual((caption["kind"], caption["location"]),
                         ("paragraph", {"section": 1, "paragraph": 1, "table": 1, "container": "caption",
                                        "container_paragraph": 1}))
        first, second = self.block(result, "각주 하나")["location"], self.block(result, "각주 둘")["location"]
        self.assertEqual((first["container_index"], second["container_index"]), (1, 2))
        # 한 칸의 서로 다른 문단에 든 각주도 칸 단위로 센다(수집 첨부 1d47192e 사례)
        self.assertEqual([self.block(result, f"칸 각주 {n}")["location"]["container_index"] for n in ("하나", "둘")], [1, 2])
        locations = [json.dumps(b["location"], sort_keys=True) for b in result["blocks"]]
        self.assertEqual(len(locations), len(set(locations)))  # 위치만으로 블록 하나를 짚을 수 있다

    def test_zip_signatures_and_entry_budgets(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:  # 첫 항목이 PDF인 무압축 ZIP
            archive.writestr("공고.pdf", _pdf([["1. First item"]]))
            archive.writestr("신청서.hwpx", _hwpx())
        stored = buffer.getvalue()
        self.assertEqual(reading.sniff(stored), "zip")
        result = self.read(stored, "묶음.zip")
        self.assertEqual((result["format"], [e["name"] for e in result["entries"]]), ("zip", ["공고.pdf", "신청서.hwpx"]))
        data = bytearray(_hwpx())
        at = data.rfind(b"PK\x05\x06")
        struct.pack_into("<HH", data, at + 8, 20000, 20000)  # EOCD가 항목 2만 개를 선언
        self.assertEqual(self.read(bytes(data))["reason"], "zip_entry_limit")
        with mock.patch.object(base, "ZIP_ENTRIES", 5):  # 묶음 밖·안 항목 수를 함께 센다
            self.assertEqual(self.read(_zip({"a.hwpx": _hwpx(), "b.hwpx": _hwpx()}))["reason"], "zip_entry_limit")
        many = _hwpx(extra={f"BinData/{n}.bin": b"x" for n in range(60)})
        with mock.patch.object(base, "EXPANDED_LIMIT", 200_000):  # 실행 파일 머리 사전 검사도 예산을 쓴다
            self.assertEqual(self.read(many)["reason"], "expansion_limit")

    def test_compression_methods_and_counts_are_capped(self):
        for method in (zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("mimetype", "application/hwp+zip")
                archive.writestr("Contents/section0.xml", SECTION)
                archive.writestr(zipfile.ZipInfo("BinData/pad.bin"), b"\0" * 100_000, compress_type=method)
            self.assertEqual(self.read(buffer.getvalue())["reason"], "zip_compression", method)
        with mock.patch.object(base, "MAX_BLOCKS", 3):
            self.assertEqual(self.read(_hwpx())[("status")], "partial")
        with mock.patch.object(base, "XML_ELEMENTS", 10):
            self.assertEqual(self.read(_hwpx())["reason"], "xml_element_limit")

    def test_scripts_and_executables_are_flagged_not_run(self):
        inert = {"Scripts/headerScripts": ALIASES.replace("var", "var ").encode("utf-16-le"),
                 "Scripts/sourceScripts": "function OnDocument_New()\r\n{\r\n //todo : \r\n}".encode("utf-16-le")}
        self.assertEqual(self.read(_hwpx(extra=inert), "a.hwpx")["flags"], [])
        active = {"Scripts/sourceScripts": "function OnDocument_New() { alert(1); }".encode("utf-16-le"),
                  "BinData/payload.bin": b"MZpayload"}
        result = self.read(_hwpx(extra=active), "a.hwpx")
        self.assertEqual((result["status"], result["flags"]), ("ok", ["active_script", "embedded_executable"]))

    def test_hostile_and_protected_packages(self):
        doctype = f"<!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]><hs:sec {HS}>&e;</hs:sec>"
        self.assertEqual(self.read(_hwpx(section=doctype))["reason"], "xml_declaration")
        deep = f"<hs:sec {HS}>" + "<a>" * 300 + "</a>" * 300 + "</hs:sec>"
        self.assertEqual(self.read(_hwpx(section=deep))["reason"], "xml_depth")
        locked = self.read(_hwpx(extra={"META-INF/manifest.xml": "<m><encryption-data/></m>"}))
        self.assertEqual((locked["status"], locked["reason"]), ("encrypted", "hwpx_password"))
        bare = f"<!DOCTYPE hs:sec><hs:sec {HS}/>"
        self.assertEqual(self.read(_hwpx(section=bare))["reason"], "xml_declaration")
        # BOM 없는 UTF-16·다른 인코딩 선언·앞쪽 잡음은 DTD 검사를 피해 갈 수 있어 파싱 전에 거부한다.
        utf16 = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY e "boom">]>'
                 f"<hs:sec {HS}>&e;</hs:sec>").encode("utf-16-le")
        latin = f'<?xml version="1.0" encoding="ISO-8859-1"?><hs:sec {HS}/>'
        for section in (utf16, latin, f"x<hs:sec {HS}/>", b"\0" + SECTION.encode()):
            self.assertEqual(self.read(_hwpx(section=section))["reason"], "xml_encoding")
        bom = "\ufeff<?xml version='1.0' encoding='UTF-8'?>" + SECTION
        self.assertEqual(self.read(_hwpx(section=bom))["status"], "ok")
        escaped = self.read(_zip({"mimetype": "application/hwp+zip", "../x.xml": "<x/>"}))
        self.assertEqual((escaped["status"], escaped["reason"]), ("failed", "zip_malformed"))

    def test_limits_keep_partial_results(self):
        with mock.patch.object(base, "TEXT_LIMIT", 40):
            result = self.read(_hwpx())
        self.assertEqual((result["status"], result["reason"]), ("partial", "text_limit"))
        self.assertTrue(result["blocks"])
        bomb = _hwpx(section=f"<hs:sec {HS}>" + _p("가" * 200_000) + "</hs:sec>")
        with mock.patch.object(base, "EXPANDED_LIMIT", 100_000):
            result = self.read(bomb)
        self.assertEqual((result["status"], result["reason"]), ("failed", "expansion_limit"))
        with mock.patch.object(base, "MAX_FILE_BYTES", 10):
            result = self.read(_hwpx())
        self.assertEqual((result["status"], result["reason"], result["file"]["sha256"]),
                         ("failed", "file_size_limit", None))  # 상한 밖 파일은 다 읽어 해시하지 않는다

    def test_format_comes_from_content_not_extension(self):
        result = self.read(_hwpx(), "붙임.pdf")
        self.assertEqual((result["format"], result["flags"]), ("hwpx", ["extension_mismatch"]))
        self.assertEqual((self.read(b"plain text")["format"], self.read(b"\x00\x01")["status"]), ("text", "unsupported"))
        old = self.read(b"HWP Document File V3.00" + b"\0" * 100, "옛 서식.hwp")
        self.assertEqual((old["reason"], old["flags"]), ("hwp3_unsupported", []))  # HWP 3.x는 .hwp와 맞다
        broken = self.read(hwp.OLE_MAGIC + b"\0" * 600, "깨진.hwp")
        self.assertEqual((broken["reason"], broken["flags"]), ("ole_malformed", []))  # 형식 미확정이면 대조 안 함
        empty = self.read(_hwpx(section=f"<hs:sec {HS}>" + _p("") + "</hs:sec>"))
        self.assertEqual((empty["status"], empty["reason"]), ("unsupported", "no_text"))
        data = bytearray(_hwpx())
        info = zipfile.ZipFile(io.BytesIO(bytes(data))).getinfo("Contents/section0.xml")
        start = info.header_offset + 30 + len(info.filename) + len(info.extra)
        data[start + 10:start + 30] = b"\xff" * 20  # deflate 바이트를 깨뜨린다
        self.assertEqual(self.read(bytes(data))["reason"], "zip_malformed")


class OfficeTest(ReadingCase):
    def test_docx_paragraphs_and_tables(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        mc = 'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"'
        body = ("<w:p><w:r><w:t>1. 행사 개요</w:t></w:r></w:p>"
                '<w:p><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr><w:tabs><w:tab w:val="left"/></w:tabs></w:pPr>'
                "<w:r><w:t>자동 번호 문단</w:t></w:r></w:p>"
                '<w:tbl><w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr><w:p><w:r><w:t>머리</w:t></w:r></w:p></w:tc>'
                "<w:tc><w:p><w:r><w:t>셋째 열</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
                "<w:p><w:r><w:t>가. 일시</w:t><w:tab/><w:t>12. 17.</w:t>"
                "<mc:AlternateContent><mc:Choice><w:t> 보임</w:t></mc:Choice><mc:Fallback><w:t> 보임</w:t></mc:Fallback>"
                "</mc:AlternateContent><w:delText>지운 글</w:delText></w:r></w:p>")
        data = _zip({"[Content_Types].xml": "<Types/>", "word/vbaProject.bin": b"\0\0",
                     "word/document.xml": f"<w:document {w} {mc}><w:body>{body}</w:body></w:document>"})
        result = self.read(data, "a.docx")
        self.assertEqual((result["format"], result["status"], result["flags"]), ("docx", "ok", ["macro"]))
        self.assertTrue(self.block(result, "자동 번호")["auto_number"])
        self.assertEqual(self.block(result, "자동 번호")["text"], "자동 번호 문단")
        cell = self.block(result, "셋째 열")
        self.assertEqual(cell["location"], {"after_paragraph": 2, "table": 1, "row": 1, "col": 3, "col_span": 1})
        last = self.block(result, "가. 일시")
        # 자동 번호 문단이 outline을 비우므로 뒤 항목은 앞 "1."을 물려받지 않는다.
        self.assertEqual((last["text"], last["outline"]), ("가. 일시\t12. 17. 보임", ["가."]))

    def test_docx_hidden_text_and_grid_before(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        body = ('<w:p><w:r><w:t>보이는 글 </w:t></w:r><w:r><w:rPr><w:vanish/></w:rPr><w:t>숨긴 글</w:t></w:r></w:p>'
                '<w:tbl><w:tr><w:trPr><w:gridBefore w:val="1"/></w:trPr><w:tc><w:p><w:r><w:t>둘째 열부터</w:t></w:r></w:p>'
                '</w:tc></w:tr></w:tbl>')
        result = self.read(_zip({"word/document.xml": f"<w:document {w}><w:body>{body}</w:body></w:document>"}), "a.docx")
        self.assertEqual(self.block(result, "보이는 글")["text"], "보이는 글")
        self.assertEqual(self.block(result, "둘째 열부터")["location"]["col"], 2)

    def test_xlsx_explicit_cells_and_time_formats(self):
        s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        data = _zip({
            "xl/workbook.xml": f'<workbook {s} {rel}><sheets><sheet name="일정" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                          'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                                          "</Relationships>",
            "xl/styles.xml": f'<styleSheet {s}><cellXfs><xf numFmtId="0"/><xf numFmtId="20"/><xf numFmtId="22"/>'
                             '<xf numFmtId="14"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet1.xml": f'<worksheet {s}><sheetData><row><c r="B7" s="1"><v>46373.7916666667</v></c>'
                                        '<c r="C7" s="2"><v>46373.7916666667</v></c><c r="D7" s="3"><v>46373.79</v></c>'
                                        "</row></sheetData></worksheet>"})
        cells = {b["location"]["cell"]: b["text"] for b in self.read(data, "a.xlsx")["blocks"]}
        self.assertEqual(cells, {"B7": "19:00", "C7": "2026-12-17T19:00", "D7": "2026-12-17"})

    def test_xlsx_cells_and_dates(self):
        s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        data = _zip({
            "xl/workbook.xml": f'<workbook {s} {rel}><sheets><sheet name="일정" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                          'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                                          "</Relationships>",
            "xl/sharedStrings.xml": f"<sst {s}><si><t>접수 기간</t></si><si><r><t>안성</t></r><r><t>시청</t></r>"
                                    "<rPh><t>あ</t></rPh></si></sst>",
            "xl/styles.xml": f'<styleSheet {s}><numFmts><numFmt numFmtId="164" formatCode="yyyy&quot;년&quot; m&quot;월&quot;"/>'
                             '<numFmt numFmtId="165" formatCode="[h]:mm"/></numFmts><cellXfs><xf numFmtId="0"/>'
                             '<xf numFmtId="14"/><xf numFmtId="164"/><xf numFmtId="20"/><xf numFmtId="31"/>'
                             '<xf numFmtId="165"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet1.xml": f'<worksheet {s}><sheetData><row r="2"><c r="A2" t="s"><v>0</v></c>'
                                        '<c r="B2" s="1"><v>46373</v></c><c t="inlineStr"><is><t>인라인</t></is></c>'
                                        '<c r="D2" s="3"><v>0.7916666666666666</v></c><c r="E2" s="4"><v>46373</v></c>'
                                        '<c r="F2" s="5"><v>1.5</v></c></row>'
                                        '<row><c t="s"><v>1</v></c><c s="2"><v>46373.5</v></c><c><v>30</v></c></row>'
                                        "</sheetData></worksheet>"})
        result = self.read(data, "a.xlsx")
        self.assertEqual((result["format"], result["status"]), ("xlsx", "ok"))
        cells = {b["location"]["cell"]: b for b in result["blocks"]}
        self.assertEqual({k: v["text"] for k, v in cells.items()},
                         {"A2": "접수 기간", "B2": "2026-12-17", "C2": "인라인", "D2": "19:00", "E2": "2026-12-17",
                          "F2": "1.5", "A3": "안성시청", "B3": "2026-12-17", "C3": "30"})  # B3 서식은 날짜만 보인다
        self.assertEqual((cells["B2"]["raw"], cells["B2"]["location"]), ("46373", {"sheet": "일정", "cell": "B2"}))


class HwpTest(ReadingCase):
    def test_body_tables_and_auto_numbers(self):
        result = self.read(_hwp(), "원서.hwp")
        self.assertEqual((result["format"], result["status"], result["flags"]), ("hwp", "ok", []))
        first = self.block(result, "열람 기간")
        self.assertEqual((first["location"], first["numbering"]), ({"section": 1, "paragraph": 1}, "4."))
        automatic = self.block(result, "자동 번호")
        self.assertEqual((automatic["auto_number"], automatic["outline"]), (True, []))  # 값 모르는 번호 뒤는 비운다
        cell = self.block(result, "응시원서 1부")
        self.assertEqual((cell["kind"], cell["outline"]), ("table_cell", ["4."]))
        self.assertEqual(cell["location"], {"section": 1, "paragraph": 2, "table": 1, "row": 1, "col": 2,
                                            "row_span": 1, "col_span": 1})
        last = self.block(result, "가. 세부")
        self.assertEqual((last["text"], last["outline"]), ("가. 세부\t사항", ["4.", "가."]))

    def test_protection_versions_scripts_and_broken_chains(self):
        self.assertEqual(self.read(_hwp(flags=1 | 0x2))["status"], "encrypted")
        self.assertEqual(self.read(_hwp(version=3))["reason"], "hwp_version")
        inert = {"JScriptVersion": b"\0" * 8, "DefaultJScript": _script_fields("function OnDocument_New()\r\n{\r\n}")}
        self.assertEqual(self.read(_hwp(scripts=inert))["flags"], [])
        active = {"DefaultJScript": _script_fields("function OnDocument_New() { alert(1); }")}
        self.assertEqual(self.read(_hwp(scripts=active))["flags"], ["active_script"])
        self.assertTrue(all(self.read(data)["reason"] == "ole_malformed" for data in _hostile_ole()))
        self.assertEqual(self.read(_long_directory(100))["status"], "ok")  # 예산이 넉넉하면 긴 사슬도 읽는다
        broken = bytearray(_hwp())
        first_dir = struct.unpack_from("<I", broken, 0x30)[0]
        struct.pack_into("<I", broken, 512 + 4 * first_dir, first_dir)  # 디렉터리 사슬이 자기 자신을 가리킴
        self.assertEqual(self.read(bytes(broken))["reason"], "ole_malformed")


    def test_picture_object(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_hwp(picture=_png()), "위치도.hwp")
        picture = next(b for b in result["blocks"] if b["kind"] == "picture")
        self.assertEqual((picture["binary"], picture["size_mm"], picture["location"]["paragraph"]),
                         ("BinData/BIN0001.png", [50.8, 25.4], 5))

    def test_cell_background_and_unplaced_pictures(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            cell = self.read(_hwp(picture=_png(), place="cell"), "칸.hwp")
            loose = self.read(_hwp(picture=_png(), place="none"), "끝.hwp")
        picture = next(b for b in cell["blocks"] if b["kind"] == "picture")
        self.assertEqual([picture["location"][key] for key in ("table", "row", "col")], [1, 1, 1])  # 칸 배경 그림
        self.assertEqual(sum(b["kind"] == "picture" for b in cell["blocks"]), 1)  # 위치 미상으로 다시 내지 않는다
        picture = loose["blocks"][-1]  # 어디에도 놓이지 않은 그림은 문서 끝에 번호 맥락 없이
        self.assertEqual((picture["kind"], picture["location"], picture["outline"]),
                         ("picture", {"unplaced": True, "picture": 1}, []))
        self.assertIn("picture_text_unread", loose["flags"])

    def test_caption_records_and_renamed_file(self):
        result = self.read(_hwp(caption="(단위: 천원)"), "원서.hwp")
        caption = self.block(result, "단위: 천원")
        self.assertEqual((caption["kind"], caption["location"]["container"], caption["location"]["table"]),
                         ("paragraph", "caption", 1))
        self.assertEqual(self.block(result, "구분")["location"]["row"], 1)  # 캡션이 칸 자리를 차지하지 않는다
        with mock.patch.object(base, "MAX_RECORDS", 5):
            self.assertEqual(self.read(_hwp())["reason"], "record_limit")
        # 게시판 표기 "[붙임2] 주민의견 제출서.hwpx"가 실제로는 HWP5인 사례: 머리로 형식을 정하고 표시한다.
        renamed = self.read(_hwp(), "[붙임2] 주민의견 제출서.hwpx")
        self.assertEqual((renamed["format"], renamed["status"], renamed["flags"]), ("hwp", "ok", ["extension_mismatch"]))

    def test_stream_limit_truncation_and_chain_end(self):
        with mock.patch.object(base, "ENTRY_LIMIT", 300):  # 압축을 푼 구역 하나의 상한
            self.assertEqual(self.read(_hwp())["reason"], "entry_size_limit")
        self.assertEqual(self.read(_hwp(cut=4))["reason"], "hwp_malformed")  # DEFLATE가 끝나지 않음
        self.assertEqual(self.read(_hwp(flags=0, tail=b"\x00\x00"))["reason"], "hwp_malformed")  # 레코드 머리가 잘림
        data = bytearray(_hwp())
        first_dir = struct.unpack_from("<I", data, 0x30)[0]
        struct.pack_into("<Q", data, (first_dir + 1) * 512 + 128 + 120, 64)  # FileHeader 선언 크기를 사슬보다 짧게
        self.assertEqual(self.read(bytes(data))["reason"], "ole_malformed")

    def test_ole_budget_is_taken_before_gathering(self):
        """긴 디렉터리 사슬·과대한 미니 스트림 선언 크기는 섹터를 모으기 전에 멈춘다."""
        original = hwp.Compound._sector

        def stop(data, budget):
            with mock.patch.object(hwp.Compound, "_sector", autospec=True, side_effect=original) as sector:
                with self.assertRaises(base.Stop) as caught:
                    hwp.Compound(data, budget)
            return caught.exception.reason, sector.call_count

        # FAT 1섹터만 읽고, 102섹터짜리 디렉터리는 모으기 전에 예산에서 멈춘다.
        self.assertEqual(stop(_long_directory(100), base.Budget(20_000)), ("expansion_limit", 1))
        # FAT 1 + 디렉터리 2섹터만 읽고 미니 스트림 섹터는 읽지 않는다.
        self.assertEqual(stop(_root_size(0xFFFFFFF0), base.Budget()), ("ole_malformed", 3))
        self.assertEqual(stop(_root_size(len(_hwp()) - 600), base.Budget(2_000)), ("expansion_limit", 3))


@unittest.skipUnless(TOOLS, "poppler(pdfinfo·pdftotext·pdftoppm)가 없습니다")
class PdfTest(ReadingCase):
    def test_text_pages_and_missing_ocr_model(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_pdf([["1. First item", "a line", "second line"], []]), "a.pdf")
        self.assertEqual((result["status"], result["reason"]), ("partial", "ocr_model_missing"))
        line = self.block(result, "a line")
        self.assertEqual((line["kind"], line["location"], line["outline"]), ("line", {"page": 1, "line": 2}, ["1."]))
        self.assertEqual(result["stats"]["ocr_skipped_pages"], 1)

    @unittest.skipUnless(shutil.which("tesseract") and pdf.tessdata(), "tesseract kor·eng 모델이 없습니다")
    def test_ocr_of_rendered_page(self):
        source = self.folder / "scan.pdf"
        source.write_bytes(_pdf([["Application deadline", "Room 204"]]))
        subprocess.run(["pdftoppm", "-r", "200", "-singlefile", "-png", source, self.folder / "scan"], check=True)
        result = read_attachment(self.folder / "scan.png")
        # 영문뿐이라 쓸 만한 줄(한글 4자 이상)이 없다: 글자는 내되 근거로 쓸 수 없어 partial
        self.assertEqual((result["format"], result["status"], result["reason"]), ("image", "partial", "ocr_unusable"))
        line = self.block(result, "deadline")
        self.assertEqual((line["kind"], line["location"]), ("ocr_line", {"page": 1, "line": 1}))
        self.assertGreater(line["confidence"], 50)

    def test_ocr_render_uses_crop_box_and_pixel_cap(self):
        """pdfinfo의 size(CropBox)와 pdftoppm 기본 MediaBox가 달라도 출력 픽셀이 상한을 넘지 않는다."""
        tricked = _pdf([[]]).replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 14400 14400] /CropBox [0 0 612 792]")
        huge = _pdf([[]]).replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 14400 14400]")
        rendered = []

        def capture(image, *_):
            rendered.append(pdf.image_size(Path(image).read_bytes()))

        with mock.patch.object(pdf, "tessdata", return_value=self.folder), mock.patch.object(pdf, "ocr", side_effect=capture):
            self.read(tricked, "a.pdf")
            with mock.patch.object(base, "OCR_MAX_PIXELS", 1_000_000):
                self.read(huge, "b.pdf")
        self.assertEqual(rendered[0], (2550, 3300))  # 612×792pt를 300dpi로
        self.assertLessEqual(rendered[1][0] * rendered[1][1], 1_000_000)

    def test_two_column_page_reads_left_then_right(self):
        result = self.read(_two_column_pdf(), "2단.pdf")
        self.assertIn("multi_column", result["flags"])
        columns = [b["location"].get("column") for b in result["blocks"]]
        self.assertEqual(columns, sorted(columns))  # 왼쪽 단 전체 → 오른쪽 단
        left, right = self.block(result, "a. left subitem"), self.block(result, "a. right subitem")
        self.assertEqual((left["location"]["column"], left["outline"]), (1, ["1.", "a."] if left["numbering"] else ["1."]))
        self.assertEqual((right["location"]["column"], right["outline"][0]), (2, "2."))
        self.assertEqual(self.block(result, "third left body")["outline"], ["1."])

    def test_two_column_table_title_and_output_limits(self):
        labels = ["Date", "Place", "Target", "Cost", "Apply", "Contact", "Notes", "Deadline"]
        values = [f"value number {n} for this row" for n in range(8)]
        table = self.read(_landscape_pdf(_text_at(40, 540, labels) + _text_at(470, 540, values)), "표.pdf")
        self.assertNotIn("multi_column", table["flags"])  # 항목|값 2열 표는 단으로 나누지 않는다
        title = "Notice Title Spanning Both Columns Of The Page"
        left = [f"left body line {n} with several words" for n in range(8)]
        right = [f"right body line {n} with several words" for n in range(8)]
        spanning = self.read(_landscape_pdf(_text_at(250, 560, [title], size=16) + _text_at(40, 500, left)
                                            + _text_at(470, 500, right)), "2단.pdf")
        self.assertIn("multi_column", spanning["flags"])
        self.assertEqual(spanning["blocks"][0]["text"], title)  # 걸친 제목을 먼저, 그다음 왼쪽·오른쪽 단
        self.assertEqual(self.block(spanning, "right body line 0")["location"]["column"], 2)
        with mock.patch.object(base, "TOOL_OUTPUT_LIMIT", 10):  # pdfinfo 출력이 상한을 넘는다
            self.assertEqual(self.read(_pdf([["text"]]))["reason"], "tool_output_limit")
        doc = base.Doc(time.monotonic() + 10)
        big = self.folder / "big.txt"
        big.write_bytes("금액 1500원\n금액 15000원\n".encode())
        limit = len("금액 1500원\n금액 150".encode())
        self.assertEqual((pdf._bounded(big, doc, limit), doc.reason), ("금액 1500원\n", "tool_output_limit"))  # 잘린 줄은 버린다

    def test_line_positions_table_rows_and_page_numbers(self):
        stream = (_text_at(72, 700, ["1. Notice heading"]) + "BT /F1 12 Tf 72 660 Td (Fee) Tj ET "
                  + "BT /F1 12 Tf 400 660 Td (Free of charge) Tj ET " + _text_at(290, 60, ["- 3 -"]))
        data = _pdf([[]]).replace(b"BT /F1 24 Tf 72 700 Td 30 TL  ET", stream.encode()).replace(
            b"<< /Length %d >>" % len(b"BT /F1 24 Tf 72 700 Td 30 TL  ET"), b"<< /Length %d >>" % len(stream))
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(data, "a.pdf")
        heading, row = self.block(result, "Notice heading"), self.block(result, "Fee")
        self.assertEqual((heading["x"], heading.get("table_like")), (72.0, None))
        self.assertEqual((row["table_like"], [cell[1] for cell in row["cells"]], row["cells"][1][0]),
                         (True, ["Fee", "Free of charge"], 400.0))
        self.assertTrue(self.block(result, "3-")["page_furniture"])  # 레이아웃이 "-3-"으로 붙여 낸다
        self.assertRegex(result["tools"]["pdftotext"], r"^\d+\.\d+")

    @unittest.skipUnless(shutil.which("tesseract") and pdf.tessdata(), "tesseract kor·eng 모델이 없습니다")
    def test_unread_and_duplicate_pages_large_images_and_picture_ocr(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_pdf([["text page"], []]), "a.pdf")
        self.assertEqual((result["status"], result["unread_pages"]), ("partial", [2]))  # 못 읽은 쪽
        twice = self.read(_pdf([[], []]), "b.pdf")
        self.assertEqual((twice["stats"].get("ocr_duplicate_pages"), twice["unread_pages"]), (1, []))  # 같은 쪽 그림
        source = self.folder / "scan.pdf"
        source.write_bytes(_pdf([["Application deadline", "Room 204"]]))
        subprocess.run(["pdftoppm", "-r", "150", "-singlefile", "-jpeg", source, self.folder / "scan"], check=True)
        jpeg = (self.folder / "scan.jpg").read_bytes()
        with mock.patch.object(base, "OCR_MAX_PIXELS", 600_000):  # 상한을 넘는 JPEG는 줄여서 읽는다
            large = self.read(jpeg, "big.jpg")
        self.assertEqual((large["status"], large["stats"]["images_shrunk"]), ("partial", 1))  # 영문뿐: ocr_unusable
        self.assertTrue(any("deadline" in b["text"] for b in large["blocks"]))
        quality = large["ocr_quality"][0]
        self.assertEqual(sorted(quality), ["evidence_ready", "lines", "median_confidence", "nothing_usable", "source",
                                           "usable_lines"])
        subprocess.run(["pdftoppm", "-r", "150", "-singlefile", "-png", source, self.folder / "scan"], check=True)
        drawn = self.read(_hwpx_with_pictures((self.folder / "scan.png").read_bytes()), "도면.hwpx")
        line = next(b for b in drawn["blocks"] if b["kind"] == "ocr_line" and "deadline" in b["text"])
        self.assertEqual(line["location"], {"section": 1, "paragraph": 1, "picture": 1, "line": 1})
        self.assertEqual(line["outline"], ["1."])  # 그림이 놓인 문단의 번호를 따른다
        # 영문뿐이라 쓸 줄(한글 4자 이상)이 없어, 칸 배경에 다시 쓴 같은 그림도 다시 읽는다
        self.assertEqual((drawn["stats"]["pictures_ocr"], drawn["stats"].get("pictures_repeated")), (2, None))

    def test_missing_ocr_tool_keeps_other_pages(self):
        tools = self.folder / "bin"
        tools.mkdir()
        for tool in ("pdfinfo", "pdftotext", "pdftoppm"):
            (tools / tool).symlink_to(shutil.which(tool))
        with mock.patch.dict(os.environ, {"PATH": str(tools)}), \
                mock.patch.object(pdf, "tessdata", return_value=self.folder):
            result = self.read(_pdf([["page one text"], [], ["page three text"]]), "a.pdf")
        self.assertEqual((result["status"], result["reason"]), ("partial", "ocr_failed"))
        self.assertEqual(self.block(result, "page three")["location"], {"page": 3, "line": 1})

    def test_malformed_pdf_fails(self):
        self.assertEqual(self.read(b"%PDF-1.4\n%%EOF\n")["status"], "failed")


class PdfBoxTest(unittest.TestCase):
    def test_crop_sizes_and_unknown_size(self):
        info = ("Page    1 CropBox:     0.00     0.00 6.12e+02 7.92E2\n"
                "Page    2 CropBox:     0 0 1e400 5\nPage    3 MediaBox:    0 0 10 10\n")
        self.assertEqual(pdf.crop_sizes(info), {1: (612.0, 792.0)})
        doc = base.Doc(time.monotonic() + 10)
        with mock.patch.object(pdf, "tessdata", return_value=Path(".")):
            pdf._ocr_pdf_page(Path("x.pdf"), 2, None, Path("."), doc, {})
        self.assertEqual((doc.reason, doc.stats["ocr_skipped_pages"]), ("page_size_unknown", 1))


class IsolationTest(ReadingCase):
    def test_isolated_matches_in_process(self):
        path = self.folder / "a.hwpx"
        path.write_bytes(_hwpx())
        self.assertEqual(read_isolated(path), read_attachment(path))

    def test_own_deadline_and_parent_kill(self):
        path = self.folder / "a.hwpx"
        path.write_bytes(_hwpx())
        self.assertEqual(read_isolated(path, seconds=0)["status"], "timeout")
        slow = self.folder / "slow.py"
        block = {"kind": "paragraph", "text": "앞부분", "location": {}, "numbering": None, "outline": []}
        slow.write_text(f"import time\nprint({json.dumps(json.dumps({'block': block}))}, flush=True)\ntime.sleep(30)\n")
        with mock.patch.object(reading, "WORKER", slow), mock.patch.object(reading, "GRACE_SECONDS", 0), \
                mock.patch.object(base, "form_signals", wraps=base.form_signals) as signals:
            result = read_isolated(path, seconds=1)
        self.assertFalse([call for call in signals.call_args_list if call.args[0]])  # 받은 블록으로 다시 계산하지 않는다
        self.assertEqual((result["status"], result["reason"], result["blocks"]), ("partial", "timeout", [block]))

    def test_output_limit_and_control_characters(self):
        path = self.folder / "a.hwpx"
        path.write_bytes(_hwpx())
        self.assertEqual(read_isolated(path, name="공고\0.hwpx")["file"]["name"], "공고.hwpx")
        with mock.patch.object(reading, "OUTPUT_LIMIT", 300):
            self.assertEqual(read_isolated(path)["reason"], "output_limit")

    @unittest.skipUnless(sys.platform != "win32", "프로세스 묶음 시험")
    def test_tools_die_with_worker(self):
        """부모가 작업자를 끄면 작업자가 띄운 외부 도구도 같이 끝난다(고아 프로세스 없음)."""
        tools = self.folder / "bin"
        tools.mkdir()
        pidfile = self.folder / "pid"
        fake = tools / "pdfinfo"
        fake.write_text(f"#!/bin/sh\necho $$ > '{pidfile}'\nexec sleep 30\n")
        fake.chmod(0o755)
        path = self.folder / "a.pdf"
        path.write_bytes(b"%PDF-1.4\n%%EOF\n")
        with mock.patch.dict(os.environ, {"PATH": f"{tools}:{os.environ['PATH']}"}), \
                mock.patch.object(reading, "GRACE_SECONDS", 0):
            self.assertIn(read_isolated(path, seconds=2)["status"], ("timeout", "failed"))
        pid = int(pidfile.read_text())
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except (ProcessLookupError, PermissionError):  # 다른 사용자의 프로세스가 번호를 다시 쓴 경우도 끝난 것
                break
            time.sleep(0.1)
        else:
            self.fail(f"외부 도구 {pid}가 남아 있습니다")

    def test_parent_does_not_rehash_and_removes_job_folder(self):
        path = self.folder / "a.hwpx"
        path.write_bytes(_hwpx())
        slow = self.folder / "slow.py"
        slow.write_text("import json, os, pathlib, time\nfolder = os.environ['TMPDIR']\n"
                        "pathlib.Path(folder, 'left.png').write_bytes(b'x')\n"
                        "print(json.dumps({'block': {'kind': 'paragraph', 'text': folder, 'location': {}, "
                        "'numbering': None, 'outline': []}}), flush=True)\ntime.sleep(30)\n")
        with mock.patch.object(reading, "WORKER", slow), mock.patch.object(reading, "GRACE_SECONDS", 0):
            result = read_isolated(path, seconds=1)
        self.assertIsNone(result["file"]["sha256"])  # 부모는 상한 밖에서 파일을 다시 읽어 해시하지 않는다
        self.assertFalse(Path(result["blocks"][0]["text"]).exists())  # 작업자를 끈 뒤 부모가 작업 폴더를 지운다

    def test_cli_exit_codes(self):
        path = self.folder / "a.hwpx"
        path.write_bytes(_hwpx())
        command = [sys.executable, "-m", "processing.reading"]
        done = subprocess.run(command + [str(path)], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual((done.returncode, json.loads(done.stdout)["status"]), (0, "ok"))
        missing = subprocess.run(command + [str(self.folder / "없음")], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(missing.returncode, 1)
        self.assertNotIn(str(self.folder), missing.stderr)  # 전체 경로를 남기지 않는다


class HwpmlAndTextTest(ReadingCase):
    """확장자는 .hwp인데 실제로는 한글 XML(HWPML)이나 평문인 첨부(복지로 실례)."""

    def test_hwpml_paragraphs_tables_and_containers(self):
        table = ('<TABLE RowCount="1" ColCount="2"><ROW>'
                 f'<CELL ColAddr="0" RowAddr="0" ColSpan="1" RowSpan="1"><PARALIST>{_mp("구분")}</PARALIST></CELL>'
                 f'<CELL ColAddr="1" RowAddr="0" ColSpan="1" RowSpan="1"><PARALIST>{_mp("· 신청서 1부")}</PARALIST></CELL>'
                 '</ROW></TABLE>')
        body = (_mp("", inner=f"<HEADER><PARALIST>{_mp('조례 머리말')}</PARALIST></HEADER>")
                + _mp("제1조(목적) 이 조례는&nbsp;지원한다.") + _mp("제2조(정의) 뜻은 다음과 같다.")
                + _mp("1. “장애인가정”이란<TAB/>세대를 말한다.") + _mp("", inner=table) + _mp("자동 번호 제목", shape="7"))
        result = self.read(_hwpml(body), "조례.hwp")
        self.assertEqual((result["format"], result["status"], result["flags"]), ("hwpml", "ok", ["extension_mismatch"]))
        first = self.block(result, "제1조(목적)")
        self.assertEqual((first["text"], first["numbering"], first["location"]),
                         ("제1조(목적) 이 조례는\xa0지원한다.", "제1조", {"section": 1, "paragraph": 2}))
        item = self.block(result, "장애인가정")
        self.assertEqual((item["text"], item["outline"]), ("1. “장애인가정”이란\t세대를 말한다.", ["제2조", "1."]))
        cell = self.block(result, "신청서 1부")
        self.assertEqual((cell["kind"], cell["location"], cell["outline"]),
                         ("table_cell", {"section": 1, "paragraph": 5, "table": 1, "row": 1, "col": 2, "row_span": 1,
                                         "col_span": 1}, ["제2조", "1."]))
        self.assertEqual(self.block(result, "머리말")["location"]["container"], "header")
        self.assertTrue(self.block(result, "자동 번호 제목")["auto_number"])

    def test_hwpml_keeps_xml_safety_rules(self):
        extra = '<!DOCTYPE HWPML [<!ENTITY nbsp "&#160;"><!ENTITY lol "lol">]>'
        external = '<!DOCTYPE HWPML [<!ENTITY nbsp SYSTEM "file:///etc/passwd">]>'
        for doctype in (extra, external):  # 표준 nbsp 하나가 아닌 DOCTYPE은 떼지 않고 거부한다
            self.assertEqual(self.read(_hwpml(_mp("본문"), doctype))["reason"], "xml_declaration", doctype)
        self.assertEqual(self.read(_hwpml(_mp("본문"), ""))["status"], "ok")  # DOCTYPE 없는 HWPML
        utf16 = _hwpml(_mp("본문")).decode().replace("utf-8", "utf-16").encode("utf-16-le")
        self.assertNotEqual(self.read(utf16)["status"], "ok")

    def test_plain_text_error_pages_and_html(self):
        text = "\r\n\r\n안성시 저소득가구 지원 조례\n제1조(목적)\n이 조례는 생활을 돕는다.\n1. 지원 대상\n".encode()
        result = self.read(text, "지원 조례.hwp")
        self.assertEqual((result["format"], result["status"], result["flags"]), ("text", "ok", ["extension_mismatch"]))
        item = self.block(result, "지원 대상")
        self.assertEqual((item["kind"], item["location"], item["outline"]), ("line", {"line": 4}, ["제1조", "1."]))
        error = self.read("요청하신 파일을 찾을 수 없습니다.".encode(), "a.hwp")
        self.assertEqual((error["format"], error["status"], error["reason"]), ("text", "unsupported", "error_page"))
        page = self.read(b"<!DOCTYPE html><html><body>login</body></html>", "a.hwp")
        self.assertEqual((page["format"], page["status"], page["reason"]), ("html", "unsupported", "html_unsupported"))
        self.assertEqual(self.read(b"\x01\x02binary", "a.hwp")["format"], "unknown")


class BundleTest(ReadingCase):
    """문서만 든 ZIP 1단계: 안의 문서를 하나씩 읽고 위치에 항목 이름을 붙인다."""

    def test_documents_inside_zip(self):
        data = _zip({"서식-신청서.hwp": _hwp(), "안내.hwpx": _hwpx(), "붙임.hwpx": _hwp(), "메모.txt": "메모"})
        result = self.read(data, "서식 묶음.zip")
        self.assertEqual((result["format"], result["status"], result["reason"]), ("zip", "partial", "entry_incomplete"))
        entries = {entry["name"]: entry for entry in result["entries"]}
        self.assertEqual({name: entry["status"] for name, entry in entries.items()},
                         {"서식-신청서.hwp": "ok", "안내.hwpx": "ok", "붙임.hwpx": "ok", "메모.txt": "unsupported"})
        self.assertEqual(entries["붙임.hwpx"]["flags"], ["extension_mismatch"])
        first = self.block(result, "열람 기간")
        self.assertEqual((first["location"], first["outline"]),
                         ({"entry": "서식-신청서.hwp", "entry_index": 1, "section": 1, "paragraph": 1}, ["4."]))
        self.assertEqual(self.block(result, "1. 목적")["location"]["entry"], "안내.hwpx")
        if TOOLS:
            inner = self.read(_zip({"공고.pdf": _pdf([["1. First item"]])}), "b.zip")
            self.assertEqual(self.block(inner, "First item")["location"],
                             {"entry": "공고.pdf", "entry_index": 1, "page": 1, "line": 1})

    def test_cp949_entry_names(self):
        korean = "서식-신청서.hwp".encode("cp949").decode("cp437")  # UTF-8 표시 없이 저장된 이름을 zipfile이 읽은 모양
        self.assertEqual(reading.entry_name(zipfile.ZipInfo(korean)), "서식-신청서.hwp")
        self.assertEqual(reading.entry_name(zipfile.ZipInfo("plain.hwp")), "plain.hwp")

    def test_nested_executable_and_budget(self):
        nested = self.read(_zip({"a.hwp": _hwp(), "b.zip": _zip({"x.hwp": _hwp()})}), "a.zip")
        self.assertEqual((nested["status"], nested["reason"]), ("partial", "zip_nested"))
        nothing = self.read(_zip({"run.json": "{}", "notes.txt": "x"}), "artifact.zip")  # 묶음 안 평문은 읽지 않는다
        self.assertEqual((nothing["status"], nothing["reason"], len(nothing["entries"])),
                         ("unsupported", "zip_no_documents", 2))
        macro_doc = _zip({"word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/'
                                               'wordprocessingml/2006/main"><w:body/></w:document>',
                          "word/vbaProject.bin": b"\0"})
        inner = self.read(_zip({"a.hwp": _hwp(), "b.docx": macro_doc}), "a.zip")
        self.assertEqual((inner["status"], inner["reason"]), ("failed", "zip_executable"))  # 안쪽 매크로도 거부
        body_macro = _zip({"word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessing'
                                                'ml/2006/main"><w:body><w:p><w:r><w:t>합성 표식</w:t></w:r></w:p></w:body>'
                                                '</w:document>', "word/vbaProject.bin": b"\0"})
        path, streamed = self.folder / "m.zip", []
        path.write_bytes(_zip({"a.hwp": _hwp(), "b.docx": body_macro}))
        rejected = read_attachment(path, emit=streamed.append)  # 거부한 묶음은 반환·스트리밍 블록이 모두 없다
        self.assertEqual((rejected["status"], rejected["reason"], rejected["blocks"], streamed),
                         ("failed", "zip_executable", [], []))
        program = self.read(_zip({"a.hwp": _hwp(), "run.exe": b"MZ\x90\x00"}), "a.zip")
        self.assertEqual((program["status"], program["reason"]), ("failed", "zip_executable"))
        with mock.patch.object(base, "EXPANDED_LIMIT", 3000):  # 묶음 전체가 해제 총량을 함께 쓴다
            self.assertEqual(self.read(_zip({"a.hwp": _hwp(), "b.hwp": _hwp()}))["reason"], "expansion_limit")


_COLLECTED = {
    "two_column": "09c832fb97d5cc76522d097015ceef55bfbf5146eb561f4764b5036a3bf41bee.pdf",
    "bundle": "eacb6d41a0fcf18db29584a93fefc217c66ff70e3ed3446763d38a133d49d706.zip",
    "renamed": "55e20d4401e8932a7f5f925d6e490fdabad03dcda52ea6f6817da89fae9644cf.hwp",
    "hwpml_birth": "8e305af687f0c698fc38d38bb84f45d2d00a0e5ab05f7431dcaa5bc7889ab03f.hwpml",
    "hwpml_bath": "02459721dd270f89e2d4835cf7c3100b1485aa2b9ed0c2b60544b052f09fef72.hwpml",
    "hwpml_funeral": "6e63c2a5d9951be7b45d2897b42671f34eecf83e8053d142d1b456ffef49a59a.hwpml",
    "text": "a4301d3af918e0adcefbd0f8fd0fca20f6d3ed6a936b314c124ac0811dff04ac.unknown",
    "quoted": "441b7770414625e24bc6bc279951e1bb50a51061ac86a2a0ba9ec544eef2b644.pdf",
    "serials": "8541d1b03fb442a895fe94bc890790d5ae1d8c1c97251c0d78c3a111946951f7.pdf",
}


def _private_work(case):
    """data/private 아래 시험용 작업 폴더(MYAI_READING_WORK는 그 밖을 받지 않는다)."""
    with mock.patch.dict(os.environ, {"MYAI_READING_WORK": ""}):
        folder = Path(tempfile.mkdtemp(prefix="test-", dir=base.work_root()))
    case.addCleanup(shutil.rmtree, folder, True)
    return folder


class SecondReviewTest(ReadingCase):
    """2차 검토(보안·미판독·위치 추정) 회귀 시험."""

    @unittest.skipUnless(OCR, "tesseract kor·eng 모델이 없습니다")
    def test_cropped_hidden_and_unplaced_pictures_are_not_ocred(self):
        cropped = self.read(_hwpx_pic(_png(), clip=(100, 0, 1000, 500)), "a.hwpx")
        self.assertEqual((cropped["stats"].get("pictures_ocr", 0), cropped["stats"]["pictures_unread_cropped"]), (0, 1))
        self.assertIn("picture_text_unread", cropped["flags"])  # 잘라 낸 영역을 OCR로 되살리지 않는다
        self.assertEqual(self.read(_hwpx_pic(_png(), clip=(0, 0, 1000, 500)), "b.hwpx")["stats"]["pictures_ocr"], 1)
        hidden = self.read(_hwpx_pic(_png(), hidden=True), "c.hwpx")
        self.assertFalse([b for b in hidden["blocks"] if b["kind"] == "picture"])  # 숨은 설명 안 그림은 다시 모으지 않는다
        self.assertEqual(self.read(_hwp(picture=_png(), crop=True), "d.hwp")["stats"]["pictures_unread_cropped"], 1)
        self.assertEqual(self.read(_hwp(picture=_png()), "e.hwp")["stats"]["pictures_ocr"], 1)
        self.assertFalse([b for b in self.read(_hwp(picture=_png(), place="hidden"), "f.hwp")["blocks"]
                          if b["kind"] == "picture"])
        loose = self.read(_hwp(picture=_png(), place="none"), "g.hwp")
        self.assertEqual((loose["stats"].get("pictures_ocr", 0), loose["stats"]["pictures_unread_unplaced"]), (0, 1))

    def test_docx_hidden_styles_and_pictures(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        styles = (f'<w:styles {w}><w:style w:type="character" w:styleId="Internal"><w:rPr><w:vanish/></w:rPr></w:style>'
                  '<w:style w:type="character" w:styleId="Derived"><w:basedOn w:val="Internal"/></w:style>'
                  '<w:style w:type="paragraph" w:styleId="Memo"><w:rPr><w:vanish/></w:rPr></w:style></w:styles>')
        body = ('<w:p><w:r><w:t>보이는 글</w:t></w:r><w:r><w:rPr><w:rStyle w:val="Internal"/></w:rPr><w:t>숨김 표식</w:t></w:r>'
                '<w:r><w:rPr><w:rStyle w:val="Derived"/></w:rPr><w:t>상속 표식</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:pStyle w:val="Memo"/></w:pPr><w:r><w:t>단락 숨김</w:t></w:r>'
                '<w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>다시 보임</w:t></w:r></w:p><w:p><w:r><w:drawing/></w:r></w:p>')
        result = self.read(_zip({"word/document.xml": f"<w:document {w}><w:body>{body}</w:body></w:document>",
                                 "word/styles.xml": styles}), "a.docx")
        self.assertEqual([b["text"] for b in result["blocks"]], ["보이는 글", "다시 보임"])
        self.assertIn("picture_text_unread", result["flags"])  # DOCX 그림은 읽지 않았다고 표시한다
        hml = self.read(_hwpml(_mp("본문", inner="<PICTURE/>")), "a.hml")
        self.assertIn("picture_text_unread", hml["flags"])

    @unittest.skipUnless(TOOLS, "poppler가 없습니다")
    def test_work_files_stay_under_private_folder(self):
        work, commands = _private_work(self), []
        original = pdf.run

        def spy(command, seconds, env=None, watch=()):
            commands.append((tempfile.gettempdir(), [str(part) for part in command]))
            return original(command, seconds, env, watch)

        bundle = _zip({"a.pdf": _pdf([["1. Item"]]), "b.hwpx": _hwpx_pic(_png())})
        with mock.patch.dict(os.environ, {"MYAI_READING_WORK": str(work)}), mock.patch.object(pdf, "run", spy):
            result = self.read(bundle, "a.zip")
        self.assertEqual((result["status"], result["reason"]), ("partial", "entry_incomplete"))  # 흰 그림: 쓸 줄 없음
        self.assertEqual([(e["name"], e["status"]) for e in result["entries"]][0], ("a.pdf", "ok"))  # PDF 항목 자체는 성공
        paths = [Path(part) for _, command in commands for part in command if part.startswith("/")]
        folders = [Path(folder) for folder, _ in commands]
        self.assertTrue(paths)
        self.assertTrue(all(path.resolve().is_relative_to(work.resolve()) for path in paths + folders), paths + folders)
        self.assertEqual(list(work.iterdir()), [])  # 판독이 끝나면 작업 폴더를 남기지 않는다

    def test_isolated_cleanup_survives_permission_error(self):
        path, work = self.folder / "a.hwpx", _private_work(self)
        path.write_bytes(_hwpx())
        with mock.patch.dict(os.environ, {"MYAI_READING_WORK": str(work)}), \
                mock.patch.object(reading.os, "killpg", side_effect=PermissionError):  # macOS의 좀비 묶음
            self.assertEqual(read_isolated(path, seconds=30)["status"], "ok")
        self.assertEqual(list(work.iterdir()), [])

    def test_zip_records_are_counted_before_zipfile(self):
        many = _zip({f"{n}.txt": "x" for n in range(10)})
        at = many.rfind(b"PK\x05\x06")
        size, offset = struct.unpack_from("<II", many, at + 12)
        fewer = bytearray(many)
        struct.pack_into("<HH", fewer, at + 8, 1, 1)  # 선언은 1개, 실제 레코드는 10개
        record = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, 10, 10, size, offset)
        locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, at, 1)
        zip64 = many[:at] + record + locator + bytes(fewer[at:])  # 옛 EOCD는 1개, zip64 기록은 10개
        self.assertEqual(len(zipfile.ZipFile(io.BytesIO(zip64)).infolist()), 10)  # zipfile은 zip64 기록을 쓴다
        with mock.patch.object(base, "ZIP_ENTRIES", 5), \
                mock.patch("processing.reading.office.zipfile.ZipFile", side_effect=AssertionError("ZipFile")):
            for data in (bytes(fewer), zip64):
                self.assertEqual(self.read(data, "a.zip")["reason"], "zip_entry_limit")

    def test_markup_rtf_json_and_bom_are_not_plain_text(self):
        self.assertEqual(self.read(b"\xef\xbb\xbf" + _hwpml(_mp("1. 목적")), "a.hml")["format"], "hwpml")
        for data, kind in ((b"<!-- x --><html><body>x</body></html>", "html"), (b'<svg xmlns="x"><text>a</text></svg>', "markup"),
                           (b"{\\rtf1\\ansi hello}", "rtf"), (b'{"error": "denied"}', "json")):
            result = self.read(data, "a.hwp")
            self.assertEqual((result["format"], result["status"], result["blocks"]), (kind, "unsupported", []), kind)
        self.assertEqual(self.read("[안성시 공고] <안내> 접수 기간".encode(), "a.txt")["format"], "text")
        self.assertEqual(reading.sniff(b"plain text\n" * 500 + b"\0tail"), "unknown")  # 뒤쪽 NUL도 본다

    def test_sniff_is_linear_and_json_has_no_parser(self):
        started = time.monotonic()
        self.assertEqual(reading.sniff(b"<!---->" * 500 + b"x"), "markup")  # 닫는 <html 없이 주석만 이어진다
        self.assertLess(time.monotonic() - started, 1)
        deep = b"[" * 100_000  # Python 3.13 json은 이 깊이에서 RecursionError(5,000은 ValueError)
        self.assertEqual((reading.sniff(deep), reading._shell("a", len(deep), deep[:4096])["format"]), ("json", "json"))
        path = self.folder / "deep.json"
        path.write_bytes(deep)
        result = read_isolated(path, seconds=30)
        self.assertEqual((result["format"], result["status"], result["blocks"]), ("json", "unsupported", []))
        started = time.monotonic()  # 이웃한 공백 수량자도 선형이다(머리글 상자 번호·HWPML 머리)
        base._BOX_NUMBER.fullmatch("1" + " " * 100_000 + "x")
        reading.hwpml._PROLOG.fullmatch(b" " * 100_000 + b"x")
        self.assertLess(time.monotonic() - started, 1)

    def test_large_jpeg_shrink_caps(self):
        def jpeg(marker, width, height):
            return (b"\xff\xd8\xff" + bytes([marker]) + b"\x00\x11\x08" + struct.pack(">HH", height, width) + b"\x03"
                    + b"\0" * 9 + b"\xff\xd9")
        doc = base.Doc(time.monotonic() + 10)
        with mock.patch.object(pdf, "run", side_effect=AssertionError("pdftoppm")):
            self.assertIsNone(pdf._prepare(jpeg(0xC2, 8000, 8000), None, self.folder, doc))  # 점진 JPEG
            self.assertIsNone(pdf._prepare(jpeg(0xC0, 20000, 20000), None, self.folder, doc))  # 선언 4억 화소

    @unittest.skipUnless(TOOLS and OCR, "poppler·tesseract가 없습니다")
    def test_unread_pages_are_not_counted_as_read(self):
        with mock.patch.object(pdf, "ocr", return_value=False):
            self.assertEqual(self.read(_pdf([[], []]), "a.pdf")["unread_pages"], [1, 2])  # 실패한 OCR을 재사용하지 않는다
        self.assertEqual(self.read(_pdf([[], []]), "b.pdf")["duplicate_pages"], [{"page": 2, "same_as": 1}])
        self.assertGreaterEqual(self.read(_pdf([["- 1 -"]]), "c.pdf")["stats"].get("ocr_pages", 0), 1)  # 쪽 번호만 있는 쪽
        blank = self.read(_png(), "d.png")
        self.assertIn("ocr_unusable", blank["flags"])
        with mock.patch.object(pdf, "tessdata", return_value=None):
            only = self.read(_hwpx_pic(_png(), label="", body=""), "e.hwpx")
        self.assertEqual((only["status"], only["reason"]), ("unsupported", "ocr_model_missing"))

    def test_picture_captions_and_failures(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_hwpx_pic(_png(), caption="접수 장소는 회의실"), "a.hwpx")
        self.assertEqual(self.block(result, "접수 장소는 회의실")["location"],
                         {"section": 1, "paragraph": 1, "picture": 1, "container": "caption", "container_paragraph": 1})
        with mock.patch.object(pdf, "tessdata", return_value=self.folder), mock.patch.object(pdf, "ocr", return_value=False):
            failed = self.read(_hwpx_pic(_png()), "c.hwpx")  # OCR 도구가 없거나 실패: 본문은 읽고 그 그림만 미판독
        self.assertEqual((failed["status"], failed["reason"], failed["stats"]["pictures_unread_failed"]),
                         ("partial", "picture_text_unread", 1))
        self.assertIn("picture_text_unread", failed["flags"])
        if OCR:
            with mock.patch.object(base, "ENTRY_LIMIT", 20_000):  # 그림 항목이 상한을 넘어도 뒤 본문은 읽는다
                broken = self.read(_hwpx_pic(_png(noise=True)), "b.hwpx")
            self.assertEqual((broken["status"], broken["stats"]["pictures_unread_missing"]), ("partial", 1))  # 본문은 끝까지
            self.block(broken, "2. 신청 기간")

    def test_xlsx_row_inference_and_minutes(self):
        s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        data = _zip({
            "xl/workbook.xml": f'<workbook {s} {rel}><sheets><sheet name="표" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                          'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                                          "</Relationships>",
            "xl/styles.xml": f'<styleSheet {s}><cellXfs><xf numFmtId="0"/><xf numFmtId="45"/></cellXfs></styleSheet>',
            "xl/worksheets/sheet1.xml": f'<worksheet {s}><sheetData><row><c r="B7" t="inlineStr"><is><t>항목</t></is></c>'
                                        '<c t="inlineStr"><is><t>값</t></is></c><c s="1"><v>0.001736111111</v></c>'
                                        "</row></sheetData></worksheet>"})
        cells = {b["location"]["cell"]: b["text"] for b in self.read(data, "a.xlsx")["blocks"]}
        self.assertEqual(cells, {"B7": "항목", "C7": "값", "D7": "02:30"})  # 150초를 mm:ss로

    @unittest.skipUnless(TOOLS, "poppler가 없습니다")
    def test_two_column_pages_have_no_coordinates(self):
        result = self.read(_two_column_pdf(), "a.pdf")
        self.assertIn("multi_column", result["flags"])
        self.assertFalse([b for b in result["blocks"] if "x" in b or "y" in b])  # 단별 좌표를 확정 못 하면 비운다


class FollowupReviewTest(ReadingCase):
    """병합 뒤 후속 지적(개인정보·저장 경계, 미판독 표시, 위치 추정, 도구 출력) 회귀 시험."""

    @unittest.skipUnless(OCR, "tesseract kor·eng 모델이 없습니다")
    def test_pictures_need_confirmed_full_view(self):
        unknown = self.read(_hwpx_pic(_png(), clip=None), "a.hwpx")  # imgClip·imgDim이 없다
        self.assertEqual((unknown["stats"].get("pictures_ocr", 0), unknown["stats"]["pictures_unread_cropped"]), (0, 1))

    def test_hidden_comment_inside_shape_is_not_searched(self):
        result = self.read(_hwp(picture=_png(), place="textbox_hidden"), "a.hwp")
        self.block(result, "상자 안 글")
        self.assertFalse([b for b in result["blocks"] if b["kind"] == "picture"])  # 바깥 개체가 숨은 그림을 잡지 않는다

    def test_docx_style_false_does_not_reveal(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        styles = (f'<w:styles {w}><w:style w:type="character" w:styleId="Internal"><w:rPr><w:vanish/></w:rPr></w:style>'
                  '<w:style w:type="character" w:styleId="Child"><w:basedOn w:val="Internal"/>'
                  '<w:rPr><w:vanish w:val="false"/></w:rPr></w:style>'
                  '<w:style w:type="paragraph" w:styleId="Memo"><w:rPr><w:vanish/></w:rPr></w:style></w:styles>')
        body = ('<w:p><w:r><w:t>보이는 글</w:t></w:r><w:r><w:rPr><w:rStyle w:val="Child"/></w:rPr><w:t>숨김 표식</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:pStyle w:val="Memo"/></w:pPr><w:r><w:rPr><w:rStyle w:val="Internal"/></w:rPr>'
                '<w:t>겹친 숨김</w:t></w:r></w:p>')
        result = self.read(_zip({"word/document.xml": f"<w:document {w}><w:body>{body}</w:body></w:document>",
                                 "word/styles.xml": styles}), "a.docx")
        self.assertEqual([b["text"] for b in result["blocks"]], ["보이는 글"])  # 스타일 안 false는 숨김을 풀지 않는다

    def test_work_root_must_stay_under_private(self):
        work = _private_work(self)
        link = work / "outside"
        link.symlink_to(self.folder, target_is_directory=True)
        for folder in (self.folder, link):  # 시스템 임시 폴더, data/private 안에서 밖을 가리키는 링크
            with mock.patch.dict(os.environ, {"MYAI_READING_WORK": str(folder)}):
                with self.assertRaises(ValueError):
                    base.work_root()
        path = self.folder / "a.hwpx"
        path.write_bytes(_hwpx())
        with mock.patch.dict(os.environ, {"MYAI_READING_WORK": str(self.folder)}), self.assertRaises(ValueError):
            read_attachment(path)  # 판독을 시작하기 전에 거부한다
        with mock.patch.dict(os.environ, {"MYAI_READING_WORK": str(work)}), \
                mock.patch.object(reading.subprocess, "Popen", side_effect=OSError("no worker")), self.assertRaises(OSError):
            read_isolated(path)
        self.assertEqual([p.name for p in work.iterdir()], ["outside"])  # 작업자를 띄우지 못해도 작업 폴더를 남기지 않는다

    def test_rejected_bundle_entries_match_output(self):
        macro_doc = _zip({"word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessing'
                                               'ml/2006/main"><w:body><w:p><w:r><w:t>합성 표식</w:t></w:r></w:p></w:body>'
                                               '</w:document>', "word/vbaProject.bin": b"\0"})
        alone = self.read(macro_doc, "a.docx")  # 단독 문서는 실행하지 않고 읽되 표시를 남긴다(설계)
        self.assertEqual((alone["status"], alone["flags"], len(alone["blocks"])), ("ok", ["macro"], 1))
        bundle = self.read(_zip({"a.hwp": _hwp(), "b.docx": macro_doc}), "a.zip")
        self.assertEqual((bundle["status"], bundle["reason"], bundle["blocks"]), ("failed", "zip_executable", []))
        self.assertEqual([(e["status"], e["reason"], e["blocks"]) for e in bundle["entries"]],
                         [("failed", "zip_executable", 0)] * 2)  # 항목 집계도 출력(블록 0개)과 같다

    def test_unread_parts_are_not_ok(self):
        with mock.patch.object(pdf, "tessdata", return_value=None):
            picture = self.read(_hwpx_pic(_png()), "a.hwpx")
        self.assertEqual((picture["status"], picture["reason"]), ("partial", "picture_text_unread"))
        self.block(picture, "2. 신청 기간")
        with mock.patch.object(pdf, "tessdata", return_value=self.folder), \
                mock.patch.object(pdf, "ocr", return_value=False) as ocr:
            twice = self.read(_hwpx_with_pictures(_png()), "b.hwpx")  # 같은 그림을 본문과 칸 배경에 둠
        self.assertEqual((ocr.call_count, twice["stats"]["pictures_unread_failed"], twice["stats"].get("pictures_repeated")),
                         (2, 2, None))  # 실패한 그림은 다른 자리에서 다시 읽는다
        if TOOLS:
            with mock.patch.object(pdf, "tessdata", return_value=None):
                number = self.read(_pdf([["1"]]), "c.pdf")  # 글자층이 쪽 번호 "1"뿐
            self.assertEqual((number["status"], number["reason"], number["unread_pages"]),
                             ("partial", "ocr_model_missing", [1]))

    def test_broken_picture_entry_keeps_body(self):
        data = bytearray(_hwpx_pic(_png()))
        info = next(i for i in zipfile.ZipFile(io.BytesIO(bytes(data))).infolist() if i.filename.startswith("BinData/"))
        data[info.header_offset + 3] = 0x05  # 그 그림 항목의 지역 머리만 깨뜨린다(중앙 디렉터리는 그대로)
        with mock.patch.object(pdf, "tessdata", return_value=self.folder):
            result = self.read(bytes(data), "a.hwpx")
        self.assertEqual((result["status"], result["reason"], result["stats"]["pictures_unread_missing"]),
                         ("partial", "zip_entry_unverified", 1))
        self.assertIn("zip_entry_unverified", result["flags"])
        self.block(result, "2. 신청 기간")
        bundle = bytearray(_zip({"a.hwp": _hwp(), "b.hwp": _hwp()}))
        info = zipfile.ZipFile(io.BytesIO(bytes(bundle))).infolist()[1]
        bundle[info.header_offset + 3] = 0x05
        self.assertEqual(self.read(bytes(bundle), "a.zip")["reason"], "zip_malformed")  # 묶음은 검사 못 한 항목이 있으면 거부

    def test_unreadable_entry_is_not_a_passed_check(self):
        for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("mimetype", "application/hwp+zip")
                archive.writestr("Contents/header.xml", HEADER)
                archive.writestr("Contents/section0.xml", SECTION)
                archive.writestr(zipfile.ZipInfo("BinData/tool.bin"), b"MZ\x90\x00" + b"\0" * 200, compress_type=method)
            data = bytearray(buffer.getvalue())
            info = zipfile.ZipFile(io.BytesIO(bytes(data))).getinfo("BinData/tool.bin")
            data[info.header_offset + 30] = ord("b")  # 지역 머리의 이름만 바꾼다: zipfile은 거부, 관대한 도구는 푼다
            result = self.read(bytes(data), "a.hwpx")
            self.block(result, "1. 목적")  # 본문은 읽는다
            self.assertLessEqual({"embedded_executable", "zip_entry_unverified"}, set(result["flags"]), method)
            self.assertEqual((result["status"], result["reason"]), ("partial", "zip_entry_unverified"), method)

    def test_closing_tags_and_bracketed_text(self):
        self.assertEqual(reading.sniff(b"</body></html>"), "markup")
        notice = "[안성시 공고] 접수 안내\n접수 기간: 12월 10일까지\n[끝]".encode()
        result = self.read(notice, "a.txt")
        self.assertEqual((result["format"], result["status"]), ("text", "ok"))

    def test_xlsx_row_from_whole_row(self):
        s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        cells = lambda *refs: "".join(f'<c{f" r=\"{ref}\"" if ref else ""} t="inlineStr"><is><t>{n}</t></is></c>'
                                      for n, ref in enumerate(refs))
        data = _zip({
            "xl/workbook.xml": f'<workbook {s} {rel}><sheets><sheet name="표" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                          'relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/>'
                                          "</Relationships>",
            "xl/worksheets/sheet1.xml": f'<worksheet {s}><sheetData><row>{cells(None, "B7", None)}</row>'
                                        f'<row>{cells("B8", None, "C9")}</row><row>{cells(None)}</row></sheetData></worksheet>'})
        got = [b["location"]["cell"] for b in self.read(data, "a.xlsx")["blocks"]]
        self.assertEqual(got, ["A7", "B7", "C7", "B8", None, "C9", None])  # 충돌한 행과 그 뒤 추정 행은 비운다

    def test_quote_attribution_is_cut_when_unsure(self):
        def run(*lines):
            doc = base.Doc(time.monotonic() + 10)
            for line in lines:
                doc.add("paragraph", line, {"n": len(doc.blocks) + 1})
            return doc
        enum = run("2. 신청자격", "「예시법」제8조(대상)", "1. 학생", "2. 교사", "3. 연구원", "다만, 예외로 한다")
        self.assertEqual([b["outline"] for b in enum.blocks[4:]], [[], []])  # 법령 3호인지 공고 제3항인지 모른다
        long = run("2. 자격", "「국가공무원법」제33조(결격사유)", "3. 입찰참가 신청 및 입찰보증금 납부에 관한 사항 안내",
                   "가. 신청기간", "○ 접수처")
        self.assertEqual([(b["outline"], b.get("quoted")) for b in long.blocks[2:]], [([], None)] * 3)
        capped = run("2. 자격", "「국가공무원법」제33조(결격사유)", *["조문 내용 줄"] * 45)
        capped.add("table_cell", "칸", {"n": 99}, track=False)
        capped.picture({"n": 100}, "x.png")
        self.assertEqual([b["outline"] for b in capped.blocks[-2:]], [[], []])  # 표·그림도 같은 상태를 따른다
        ocr = base.Doc(time.monotonic() + 10)
        for text, score in (("2. 자격", 90.0), ("「국가공무원법」제33조(결격사유)", 90.0), ("3. 신청", 40.0), ("접수 안내", 90.0)):
            ocr.add("ocr_line", text, {"line": len(ocr.blocks) + 1}, confidence=score)
        self.assertEqual([b["outline"] for b in ocr.blocks[2:]], [[], []])  # 인용 중 저신뢰 번호에서도 끊는다

    def test_tool_output_is_capped_while_running(self):
        noisy = [sys.executable, "-c", "import sys, time; sys.stdout.write('x' * 5_000_000); sys.stdout.flush(); time.sleep(30)"]
        started = time.monotonic()
        with self.assertRaises(base.Stop) as caught:
            base.run(noisy, 5)
        self.assertEqual(caught.exception.reason, "tool_output_limit")
        self.assertLess(time.monotonic() - started, 4)  # 도구가 끝나길 기다리지 않는다
        target = self.folder / "out.txt"
        writer = [sys.executable, "-c", f"import time; f = open({str(target)!r}, 'w'); f.write('y' * 5_000_000); "
                                         "f.flush(); time.sleep(30)"]
        with self.assertRaises(base.Stop) as caught:
            base.run(writer, 5, watch=[(target, 1000)])
        self.assertEqual(caught.exception.reason, "tool_output_limit")


def _ic(ref, text):
    """XLSX 인라인 문자열 칸(ref가 None이면 주소 없음)."""
    attribute = f' r="{ref}"' if ref else ""
    return f'<c{attribute} t="inlineStr"><is><t>{text}</t></is></c>'


def _xlsx(sheets):
    """(이름, 상태, sheetData 안쪽, cols) 목록으로 만든 최소 XLSX."""
    s = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    book = "".join(f'<sheet name="{name}" sheetId="{n}" r:id="rId{n}"' + (f' state="{state}"' if state else "") + "/>"
                   for n, (name, state, _, _) in enumerate(sheets, 1))
    rels = "".join(f'<Relationship Id="rId{n}" Target="worksheets/sheet{n}.xml"/>' for n in range(1, len(sheets) + 1))
    entries = {"xl/workbook.xml": f"<workbook {s} {rel}><sheets>{book}</sheets></workbook>",
               "xl/_rels/workbook.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                                             f'relationships">{rels}</Relationships>'}
    for n, (_, _, rows, cols) in enumerate(sheets, 1):
        entries[f"xl/worksheets/sheet{n}.xml"] = f"<worksheet {s}>{cols}<sheetData>{rows}</sheetData></worksheet>"
    return _zip(entries)


def _restored(data):
    """같은 항목을 무압축(STORED)으로 다시 묶는다."""
    source, buffer = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for info in source.infolist():
            archive.writestr(info.filename, source.read(info.filename))
    return bytearray(buffer.getvalue())


def _damaged(data, name):
    """그 항목 자료의 101번째 바이트만 뒤집는다: 앞 4바이트 검사는 통과하고 전체를 읽을 때(CRC) 깨진다."""
    info = zipfile.ZipFile(io.BytesIO(bytes(data))).getinfo(name)
    data[info.header_offset + 30 + len(info.filename.encode()) + len(info.extra) + 100] ^= 0xFF
    return bytes(data)


class CodexFollowupTest(ReadingCase):
    """b27c1d1 확인(codex)에서 나온 회귀·표시 문제의 회귀 시험(재현 입력 그대로)."""

    def test_default_empty_script_does_not_reject_bundle(self):
        empty = "function OnDocument_New()\n{\n}\n".encode("utf-16-le")  # 한글이 저장할 때 넣는 빈 기본 함수
        bundle = self.read(_zip({"a.hwpx": _hwpx(extra={"Scripts/sourceScripts.js": empty}), "b.hwp": _hwp()}), "a.zip")
        self.assertEqual((bundle["status"], bundle["reason"]), ("ok", None))
        self.assertTrue(bundle["blocks"])
        active = self.read(_hwpx(extra={"Scripts/sourceScripts.js": "alert(1)".encode("utf-16-le")}), "b.hwpx")
        self.assertLessEqual({"active_script", "embedded_executable"}, set(active["flags"]))  # 빈 기본이 아니면 실행 파일

    def test_rejected_bundle_lists_every_entry(self):
        macro_doc = _zip({"word/document.xml": '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessing'
                                               'ml/2006/main"><w:body/></w:document>', "word/vbaProject.bin": b"\0"})
        bundle = self.read(_zip({"a.hwp": _hwp(), "b.docx": macro_doc, "c.hwp": _hwp()}), "a.zip")
        self.assertEqual([(e["name"], e["status"], e["reason"], e["blocks"]) for e in bundle["entries"]],
                         [(name, "failed", "zip_executable", 0) for name in ("a.hwp", "b.docx", "c.hwp")])

    def test_scalar_json_arrays_are_json(self):
        for data in (b"[1, 2]", b"[true, null]", b" [ -3.5e2 ] "):
            self.assertEqual(reading.sniff(data), "json", data)
        for text in ("[1] 신청 방법 안내", "[안성시 공고] 접수 안내\n[끝]"):
            self.assertEqual(reading.sniff(text.encode()), "text", text)

    def test_inferred_xlsx_cell_never_takes_an_explicit_address(self):
        data = _xlsx([("표", None, f"<row>{_ic(None, '111')}{_ic('A7', '222')}</row>", "")])
        self.assertEqual([b["location"]["cell"] for b in self.read(data, "a.xlsx")["blocks"]], [None, "A7"])

    def test_page_number_pages_and_unusable_picture_reuse(self):
        self.assertEqual([pdf._has_text(lines) for lines in (["1쪽"], ["- 2 -", "Page 3"], ["1. 신청 기간"])],
                         [False, False, True])  # 쪽 번호 블록은 본문 유무에서 뺀다
        if TOOLS:
            with mock.patch.object(pdf, "tessdata", return_value=None):
                page = self.read(_pdf([["Page 1"]]), "a.pdf")
            self.assertEqual((page["status"], page["reason"], page["unread_pages"]), ("partial", "ocr_model_missing", [1]))

        def empty_ocr(image, page, folder, doc, models, dpi=None, location=None, track=True):
            doc.ocr_quality.append({"source": location, "lines": 0, "median_confidence": None, "usable_lines": 0,
                                    "evidence_ready": False, "nothing_usable": True})
            return True  # 정상 종료했지만 0줄

        with mock.patch.object(pdf, "tessdata", return_value=self.folder), \
                mock.patch.object(pdf, "ocr", side_effect=empty_ocr) as ocr:
            twice = self.read(_hwpx_with_pictures(_png()), "b.hwpx")
        self.assertEqual((ocr.call_count, twice["stats"].get("pictures_repeated")), (2, None))

        def usable_ocr(image, page, folder, doc, models, dpi=None, location=None, track=True):
            doc.ocr_quality.append({"source": location, "lines": 5, "median_confidence": 90.0, "usable_lines": 5,
                                    "evidence_ready": True, "nothing_usable": False})
            return True

        with mock.patch.object(pdf, "tessdata", return_value=self.folder), \
                mock.patch.object(pdf, "ocr", side_effect=usable_ocr) as ocr:
            once = self.read(_hwpx_with_pictures(_png()), "c.hwpx")
        self.assertEqual((ocr.call_count, once["stats"].get("pictures_repeated")), (1, 1))  # 쓸 줄을 얻은 그림만 재사용

    def test_tool_output_limit_is_checked_after_exit_and_kept(self):
        quick = [sys.executable, "-c", "import sys; sys.stderr.write('12345')"]
        with mock.patch.object(base, "TOOL_OUTPUT_LIMIT", 4), self.assertRaises(base.Stop) as caught:
            base.run(quick, 10)
        self.assertEqual(caught.exception.reason, "tool_output_limit")
        doc, out = base.Doc(time.monotonic() + 10), self.folder / "short.txt"
        out.write_text("short line\n")
        with mock.patch.object(pdf, "run", side_effect=base.Stop("tool_output_limit")):
            self.assertEqual(pdf._extract(["pdftotext"], out, doc), 0)
        self.assertEqual(doc.reason, "tool_output_limit")  # 살린 줄을 써도 상한 사유는 남는다

    def test_hidden_xlsx_rows_columns_and_sheets_are_skipped(self):
        rows = f'<row r="1">{_ic("A1", "보임")}{_ic("C1", "숨긴 열")}</row><row r="7" hidden="1">{_ic("B7", "숨긴 행")}</row>'
        data = _xlsx([("표", None, rows, '<cols><col min="3" max="3" hidden="1"/></cols>'),
                      ("숨김", "hidden", f'<row r="1">{_ic("A1", "숨은 시트")}</row>', "")])
        self.assertEqual([b["text"] for b in self.read(data, "a.xlsx")["blocks"]], ["보임"])

    def test_hidden_comments_in_captions_and_table_style_vanish(self):
        hidden = "<hp:ctrl><hp:hiddenComment><hp:subList>" + _p("숨은 캡션 설명") + "</hp:subList></hp:hiddenComment></hp:ctrl>"
        picture = (f'<hp:pic {HC}><hp:sz width="14400" height="7200"/><hc:img binaryItemIDRef="image1"/>'
                   f'<hp:caption><hp:subList>{_p("그림 캡션", inner=hidden)}</hp:subList></hp:caption></hp:pic>')
        table = (f'<hp:tbl><hp:caption><hp:subList>{_p("표 캡션", inner=hidden)}</hp:subList></hp:caption>'
                 '<hp:tr><hp:tc><hp:subList>' + _p("칸") + '</hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/>'
                 '<hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc></hp:tr></hp:tbl>')
        section = f"<hs:sec {HS}>" + _p("1. 위치", inner=picture) + _p("", inner=table) + "</hs:sec>"
        with mock.patch.object(pdf, "tessdata", return_value=None):
            texts = [b["text"] for b in self.read(_hwpx(section=section), "a.hwpx")["blocks"]]
        self.assertLessEqual({"그림 캡션", "표 캡션"}, set(texts))
        self.assertFalse([text for text in texts if "숨은 캡션" in text])
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        styles = f'<w:styles {w}><w:style w:type="table" w:styleId="Hidden"><w:rPr><w:vanish/></w:rPr></w:style></w:styles>'
        body = ('<w:p><w:r><w:t>본문</w:t></w:r></w:p><w:tbl><w:tblPr><w:tblStyle w:val="Hidden"/></w:tblPr>'
                '<w:tr><w:tc><w:p><w:r><w:t>숨긴 표</w:t></w:r></w:p></w:tc></w:tr></w:tbl>')
        docx = self.read(_zip({"word/document.xml": f"<w:document {w}><w:body>{body}</w:body></w:document>",
                               "word/styles.xml": styles}), "a.docx")
        self.assertEqual([b["text"] for b in docx["blocks"]], ["본문"])

    def test_late_zip_corruption_is_counted_and_rejects_bundles(self):
        document = _damaged(_restored(_hwpx_pic(_png(noise=True))), "BinData/image1.png")
        with mock.patch.object(pdf, "tessdata", return_value=self.folder):
            result = self.read(document, "a.hwpx")
        self.assertEqual((result["status"], result["reason"], result["stats"].get("zip_unreadable_entries")),
                         ("partial", "zip_entry_unverified", 1))
        self.assertIn("zip_entry_unverified", result["flags"])
        self.block(result, "2. 신청 기간")
        large = _hwp() + b"\0" * 10_000  # 4KiB보다 커야 앞부분 검사(한 번에 4KiB)에서 CRC가 드러나지 않는다
        for early in (False, True):  # 앞부분 검사에서 드러난 손상, 항목을 끝까지 읽다 드러난 손상
            bundle = self.read(_damaged(_restored(_zip({"a.hwp": _hwp(), "b.hwp": _hwp() if early else large})), "b.hwp"),
                               "a.zip")
            self.assertEqual((bundle["status"], bundle["reason"], bundle["blocks"]), ("failed", "zip_malformed", []), early)
            self.assertEqual([(e["status"], e["blocks"]) for e in bundle["entries"]], [("failed", 0)] * 2, early)

    def test_quote_counterexamples(self):
        def run(*lines):
            doc = base.Doc(time.monotonic() + 10)
            for line in lines:
                doc.add("paragraph", line, {"n": len(doc.blocks) + 1})
            return doc
        circled = run("① 신청자격", "① 「예시법」제8조(대상)", "② 다음 각 호의 어느 하나에 해당하는 자", "1. 학생")
        self.assertEqual([b["outline"] for b in circled.blocks[2:]], [[], []])  # 법령의 ②를 공고 제②항으로 올리지 않는다
        titled = run("2. 자격", "「국가공무원법」제33조(결격사유)")
        base.box_heading(titled, [(1, 1, "3. 접수기간")])  # 한 칸짜리 표 제목
        titled.add("table_cell", "3. 접수기간", {"n": 3, "row": 1, "col": 1}, track=False)
        titled.add("paragraph", "신청 안내", {"n": 4})
        self.assertEqual([(b["outline"], b.get("quoted")) for b in titled.blocks[2:]], [(["3."], None), (["3."], None)])
        cells = run("2. 자격", "「국가공무원법」제33조(결격사유)")
        for n in range(45):
            cells.add("table_cell", f"칸 {n}", {"n": n}, track=False)  # 표 칸도 인용 길이로 센다
        cells.add("paragraph", "이어지는 글", {"n": 99})
        self.assertEqual((cells.blocks[-1]["outline"], cells.blocks[-1].get("quoted")), ([], None))


class FinalRoundTest(ReadingCase):
    """마지막 회차(862e755 확인) 회귀·간단 2건의 회귀 시험(codex 재현 입력 그대로)."""

    def test_json_rule_narrows_develop(self):
        for data in (b"[1, 2]", b"[true, null]", b"[1]", b"\xef\xbb\xbf[1]", b"[1]" + b" " * 5000):
            self.assertEqual(reading.sniff(data), "json", data[:12])
        for text in ("[1, 2차] 접수 일정", "[1] 신청 방법", "[안성시 공고] 접수 안내\n[끝]"):
            self.assertEqual(reading.sniff(text.encode()), "text", text)

    def test_bundle_entry_over_size_limit_keeps_other_entries(self):
        with mock.patch.object(base, "ENTRY_LIMIT", 8 * 1024):
            bundle = self.read(_zip({"a.hwpx": _hwpx(), "b.bin": b"\0" * 16 * 1024, "c.hwpx": _hwpx()}), "a.zip")
        self.assertEqual((bundle["status"], bundle["reason"]), ("partial", "entry_incomplete"))
        self.assertEqual([(e["name"], e["status"], e["reason"]) for e in bundle["entries"]],
                         [("a.hwpx", "ok", None), ("b.bin", "failed", "entry_size_limit"), ("c.hwpx", "ok", None)])
        self.assertEqual(len(bundle["blocks"]), 2 * len(self.read(_hwpx(), "d.hwpx")["blocks"]))
        # 끝까지 읽지 못한 항목은 형식·매크로·중첩 ZIP 검사를 받지 못했다. 검사 통과로 치지 않고 표시한다.
        self.assertIn("zip_entry_unverified", bundle["flags"])
        self.assertEqual([("zip_entry_unverified" in e["flags"]) for e in bundle["entries"]], [False, True, False])

    def test_table_inside_caption_does_not_change_outline(self):
        legend = ('<hp:tbl><hp:tr><hp:tc><hp:subList>' + _p("3. 도면 범례") + '</hp:subList><hp:cellAddr colAddr="0" '
                  'rowAddr="0"/><hp:cellSpan colSpan="1" rowSpan="1"/></hp:tc></hp:tr></hp:tbl>')
        picture = (f'<hp:pic {HC}><hp:sz width="14400" height="7200"/><hc:img binaryItemIDRef="image1"/>'
                   f'<hp:caption><hp:subList>{_p("", inner=legend)}</hp:subList></hp:caption></hp:pic>')
        section = f"<hs:sec {HS}>" + _p("2. 사업 위치", inner=picture) + _p("○ 위치는 도면과 같음") + "</hs:sec>"
        with mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_hwpx(section=section), "a.hwpx")
        self.block(result, "3. 도면 범례")  # 캡션 안 표 글자는 읽는다
        self.assertEqual(self.block(result, "위치는 도면과 같음")["outline"], ["2."])

    @unittest.skipUnless(TOOLS, "poppler가 없습니다")
    def test_output_limit_reason_survives_missing_ocr(self):
        original = pdf._bounded

        def short_words(path, doc, limit=None):  # 단어 좌표 출력만 128바이트에서 자른다
            return original(path, doc, 128 if path.name == "words.html" else limit)

        with mock.patch.object(pdf, "_bounded", short_words), mock.patch.object(pdf, "tessdata", return_value=None):
            result = self.read(_pdf([["First page body text"], ["Page 2"]]), "a.pdf")
        self.assertEqual((result["status"], result["reason"], result["unread_pages"]), ("partial", "tool_output_limit", [2]))

    def test_page_number_with_total_pages(self):
        self.assertEqual([pdf._has_text(lines) for lines in (["Page 1 of 1"], ["Page 1/1"], ["page 2 of 10"])],
                         [False, False, False])
        if TOOLS:
            with mock.patch.object(pdf, "tessdata", return_value=None):
                result = self.read(_pdf([["Page 1 of 1"]]), "a.pdf")
            self.assertEqual((result["status"], result["reason"], result["unread_pages"]), ("partial", "ocr_model_missing", [1]))
            self.assertTrue(self.block(result, "Page 1")["page_furniture"])

    def test_unchecked_entries_decide_status(self):
        w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        visible = bytearray(_zip({"word/document.xml": f"<w:document {w}><w:body><w:p><w:r><w:t>보이는 본문</w:t></w:r>"
                                                       "</w:p></w:body></w:document>", "Scripts/notes.txt": "메모" * 100}))
        info = zipfile.ZipFile(io.BytesIO(bytes(visible))).getinfo("Scripts/notes.txt")
        visible[info.header_offset + 30] = ord("s")  # 지역 머리 이름만 바꾼다(scripts/ 항목도 검사한다)
        result = self.read(bytes(visible), "a.docx")
        self.assertEqual((result["status"], result["reason"]), ("partial", "zip_entry_unverified"))
        self.assertIn("zip_entry_unverified", result["flags"])
        empty = bytearray(_zip({"word/document.xml": f"<w:document {w}><w:body/></w:document>",
                                "word/media/note.bin": b"x" * 100}))
        info = zipfile.ZipFile(io.BytesIO(bytes(empty))).getinfo("word/media/note.bin")
        empty[info.header_offset + 30] = ord("W")
        result = self.read(bytes(empty), "b.docx")
        self.assertEqual((result["status"], result["reason"]), ("unsupported", "zip_entry_unverified"))  # no_text보다 먼저


def _manifest_row(status, data=None, file=None, **fields):
    """수집기 manifest 첨부 줄(스냅숏 형식 필드). data가 있으면 그 바이트의 SHA-256·크기를 적는다."""
    return {"origin": "public", "event_id": "e1", "notice_title": "합성 공지", "document_version_id": "v1",
            "document_id": "d1", "board": "notice", "page_status": "fetched", "attachment_index": 1,
            "kind": "attachment", "label": None, "source_url": "https://www.anseong.go.kr/synthetic", "status": status,
            "reason": None, "fetch_method": "http", "file": file, "bytes": len(data) if data else None,
            "sha256": hashlib.sha256(data).hexdigest() if data else None, "server_filename": None,
            "format_by_extension": None, "format_by_header": None, "personal_data_suspected": False, **fields}


class BatchTest(unittest.TestCase):
    """수집 폴더 일괄 판독·색인(processing.reading.batch): 합성 수집 폴더로 결과·색인·건너뛰기·저장 경계를 본다."""

    def setUp(self):
        self.work = _private_work(self)  # data/private 아래(출력 폴더 경계 안)
        self.collected = self.work / "collected"
        (self.collected / "files").mkdir(parents=True)
        claimed = "manifest가 기록한 원래 바이트".encode()
        self.data = {"hwpx": _hwpx(), "text": "합성 안내문\n1. 신청 기간: 12월 1일부터".encode(), "png": _png(),
                     "claimed": claimed, "outside": _hwpx(extra={"Contents/note.xml": "<a/>"})}
        self.sha = {key: hashlib.sha256(data).hexdigest() for key, data in self.data.items()}
        files = {key: f"files/{self.sha[key]}.{fmt}" for key, fmt in
                 (("hwpx", "hwpx"), ("text", "text"), ("png", "png"), ("claimed", "hwpx"))}
        for key in ("hwpx", "text", "png"):
            (self.collected / files[key]).write_bytes(self.data[key])
        (self.collected / files["claimed"]).write_bytes(b"PK\x03\x04 tampered")  # 저장 뒤 바뀐 파일
        (self.work / "outside.hwpx").write_bytes(self.data["outside"])  # 해시는 맞지만 수집 폴더 밖
        hwpx = {"format_by_header": "hwpx", "format_by_extension": "hwpx"}
        rows = [_manifest_row("saved", self.data["hwpx"], files["hwpx"], label="공고문.hwpx", **hwpx),
                _manifest_row("saved", self.data["hwpx"], files["hwpx"], label="공고문 사본.hwpx", event_id="e2",
                              document_version_id="v2", personal_data_suspected=True, **hwpx),
                _manifest_row("saved_unverified", self.data["text"], files["text"], label="안내", server_filename="안내.txt",
                              format_by_header="text"),
                # 옛 형식(병합 수집) 줄: stale·absent_since·attempts가 있어도 저장된 줄이면 읽는다
                _manifest_row("saved", self.data["png"], files["png"], label="포스터.png", format_by_header="png",
                              attempts=1, stale=True, absent_since="2026-12-04T00:00:00+09:00"),
                _manifest_row("saved", claimed, files["claimed"], label="바뀐 파일.hwpx", **hwpx),
                _manifest_row("saved", self.data["outside"], "../outside.hwpx", label="밖 파일.hwpx", **hwpx),
                _manifest_row("saved", b"x", "files/x.hwpx", sha256="../../escape"),  # 결과 파일 이름이 될 해시가 경로
                _manifest_row("no_attachments", attachment_index=None, kind=None),
                _manifest_row("failed", b"<html>", None, format_by_header="html")]
        (self.collected / "manifest.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows) + "\n", encoding="utf-8")

    def batch(self, *arguments, collected=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = batch.main(["--collected", str(collected or self.collected), *arguments])
        return code, out.getvalue(), err.getvalue()

    def test_reads_saved_files_once_and_indexes(self):
        before = {path.name: path.read_bytes() for path in (self.collected / "files").iterdir()}
        spy = mock.Mock(side_effect=read_isolated)
        with mock.patch.object(batch, "read_isolated", spy):
            code, out, err = self.batch("--workers", "1")
        self.assertEqual(code, 0)
        read = self.collected / "read"  # 기본 출력 폴더
        # ⑤ 해시가 다르거나 수집 폴더 밖을 가리키는 파일은 판독하지 않는다
        self.assertEqual(sorted(Path(call.args[0]).stem for call in spy.call_args_list),
                         sorted(self.sha[key] for key in ("hwpx", "text", "png")))
        self.assertEqual({path.name for path in read.glob("*.json")},
                         {f"{self.sha[key]}.json" for key in ("hwpx", "text", "png")})
        # ① 저장된 줄 7개 → 고유 파일 5개(같은 파일이 두 공지에 붙음). 저장되지 않은 줄·해시가 아닌 줄은 뺀다
        index = (read / "index.jsonl").read_text(encoding="utf-8")
        rows = {row["sha256"]: row for row in map(json.loads, index.splitlines())}
        self.assertEqual(list(rows), [self.sha[key] for key in ("hwpx", "text", "png", "claimed", "outside")])
        self.assertFalse(list(self.work.rglob("escape*")))
        document = rows[self.sha["hwpx"]]
        self.assertEqual((document["status"], document["read_format"], document["sha_match"], document["name"],
                          document["other_names"], document["event_ids"], document["document_version_ids"],
                          document["personal_data_suspected"]),
                         ("ok", "hwpx", True, "공고문.hwpx", ["공고문 사본.hwpx"], ["e1", "e2"], ["v1", "v2"], True))
        self.assertEqual((rows[self.sha["text"]]["name"], rows[self.sha["text"]]["read_format"]), ("안내.txt", "text"))
        for key, reason in (("claimed", "sha_mismatch"), ("outside", "file_missing")):
            row = rows[self.sha[key]]
            self.assertEqual((row["status"], row["reason"], row["sha_match"], row["blocks"]), ("not_read", reason, False, 0))
        runs = [json.loads(line) for line in (read / "runs.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(runs), 5)
        self.assertTrue(all(run["reader_version"] == base.READER_VERSION and run["seconds"] >= 0 for run in runs))
        # 결과는 고치지 않는다: 단일 파일 CLI 출력과 바이트까지 같다
        cli = subprocess.run([sys.executable, "-m", "processing.reading", str(self.collected / f"files/{self.sha['hwpx']}.hwpx"),
                              "--name", "공고문.hwpx"], cwd=ROOT, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(cli.stdout, (read / f"{self.sha['hwpx']}.json").read_bytes())
        # 수집 폴더는 읽기만 한다(기본 출력 폴더 read/만 생긴다)
        self.assertEqual({path.name: path.read_bytes() for path in (self.collected / "files").iterdir()}, before)
        self.assertEqual(sorted(path.name for path in self.collected.iterdir()), ["files", "manifest.jsonl", "read"])
        # ⑥ 표준 출력·오류에는 집계만: 이름·경로·주소·해시가 없다
        self.assertIn("판독하지 않음(해시 불일치·파일 없음) 2개", out)
        self.assertIn("[사유 × 상태]", out)
        for text in (out, err):
            for secret in (str(self.work), "files/", "https://", "공고문", "안내.txt", "포스터", "바뀐 파일", "밖 파일",
                           *(sha[:8] for sha in self.sha.values())):
                self.assertNotIn(secret, text)
        # ② 다시 실행하면 결과가 있는 파일은 건너뛴다(판독하지 않은 파일은 해시만 다시 본다)
        spy.reset_mock()
        with mock.patch.object(batch, "read_isolated", spy):
            code, out, _ = self.batch()
        self.assertEqual(code, 0)
        spy.assert_not_called()
        self.assertIn("결과가 있어 건너뜀 3개", out)
        again = [json.loads(line) for line in (read / "runs.jsonl").read_text(encoding="utf-8").splitlines()][5:]
        self.assertEqual(sorted(run["reason"] for run in again), ["file_missing", "sha_mismatch"])
        # ③ --index-only는 판독·기록 없이 있는 결과로 색인만 다시 만든다
        index, history = (read / "index.jsonl").read_bytes(), (read / "runs.jsonl").read_bytes()
        (read / "index.jsonl").unlink()
        with mock.patch.object(batch, "read_isolated", spy), mock.patch.object(batch, "_digest", spy):
            self.assertEqual(self.batch("--index-only")[0], 0)
        spy.assert_not_called()
        self.assertEqual(((read / "index.jsonl").read_bytes(), (read / "runs.jsonl").read_bytes()), (index, history))

    def test_saved_row_without_path_is_indexed_as_missing(self):
        lost = "경로가 빠진 저장 줄".encode()
        rows = [_manifest_row("saved", lost, None, label="경로 없는 파일.hwpx"),
                # 같은 파일의 다른 줄에 경로가 있으면 그 경로로 읽는다
                _manifest_row("saved", self.data["text"], None, label="안내 사본"),
                _manifest_row("saved_unverified", self.data["text"], f"files/{self.sha['text']}.text", label="안내",
                              format_by_header="text")]
        (self.collected / "manifest.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
        code, out, _ = self.batch("--workers", "1")
        self.assertEqual(code, 0)
        index = (self.collected / "read/index.jsonl").read_text(encoding="utf-8")
        found = {row["sha256"]: row for row in map(json.loads, index.splitlines())}
        missing, text = found[hashlib.sha256(lost).hexdigest()], found[self.sha["text"]]
        self.assertEqual((missing["status"], missing["reason"], missing["name"]),
                         ("not_read", "file_missing", "경로 없는 파일.hwpx"))
        self.assertEqual((text["read_format"], text["sha_match"], text["name"], text["other_names"]),
                         ("text", True, "안내 사본", ["안내"]))
        self.assertIn("고유 파일 2개", out)
        self.assertIn("판독하지 않음(해시 불일치·파일 없음) 1개", out)

    def test_truncated_run_record_does_not_block_indexing(self):
        self.assertEqual(self.batch("--workers", "1")[0], 0)
        read = self.collected / "read"
        index = (read / "index.jsonl").read_bytes()
        with (read / "runs.jsonl").open("a", encoding="utf-8") as stream:
            stream.write('{"sha256": "' + self.sha["hwpx"][:20])  # 기록을 쓰다 끊긴 마지막 줄
        code, out, _ = self.batch("--index-only")
        self.assertEqual((code, (read / "index.jsonl").read_bytes()), (0, index))
        self.assertIn("색인 5줄", out)

    def test_output_must_stay_under_private(self):
        outside = Path(tempfile.mkdtemp())  # 시스템 임시 폴더
        self.addCleanup(shutil.rmtree, outside, True)
        link = self.work / "link"
        link.symlink_to(outside, target_is_directory=True)
        # ④ data/private 밖, data/private 안에서 밖을 가리키는 링크, data/private 자체는 만들기 전에 거부한다
        for target in (outside / "read", link / "read", self.work.parents[1]):
            code, _, err = self.batch("--out", str(target), "--index-only")
            self.assertEqual(code, 1)
            self.assertIn("data/private 아래", err)
            self.assertNotIn(str(outside), err)
        self.assertEqual(list(outside.iterdir()), [])
        shutil.copytree(self.collected, outside / "collected")  # 기본값(<수집 폴더>/read)도 같은 판정
        self.assertEqual(self.batch(collected=outside / "collected")[0], 1)
        self.assertFalse((outside / "collected/read").exists())
        # worktree면 본 작업 트리의 data/private(수집기가 쓰는 곳)도 받는다. 그 자체는 받지 않는다
        main = Path(os.path.realpath(outside))
        with mock.patch.object(base, "_main_private", return_value=main):
            self.assertEqual(base.private_folder(outside / "read", "출력 폴더"), main / "read")
            with self.assertRaises(ValueError):
                base.private_folder(outside, "출력 폴더")
        # 같은 출력 폴더를 쓰는 다른 실행이 있으면 멈춘다
        read = self.collected / "read"
        read.mkdir()
        held = os.open(read, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, held)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        code, _, err = self.batch("--index-only")
        self.assertEqual((code, "다른 실행" in err, (read / "index.jsonl").exists()), (1, True, False))


class CollectedAttachmentTest(unittest.TestCase):
    """수집 첨부(data/private/attachments-20261205, 파일 이름이 SHA-256) 실례. 없으면 건너뛴다."""

    def path(self, key):
        path = COLLECTED / _COLLECTED[key]
        if not path.is_file():
            self.skipTest(f"수집 첨부 없음: {path}")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), path.stem)
        return path

    @unittest.skipUnless(TOOLS, "poppler가 없습니다")
    def test_two_column_notice_keeps_item_numbers(self):
        """2027 과천 바로마켓 모집공고(가로 모아찍기) 2쪽: 제3항 제출서류가 다른 항 번호를 받지 않는다."""
        result = read_attachment(self.path("two_column"), "2027년 과천 바로마켓 참여자 모집공고.pdf")
        self.assertIn("multi_column", result["flags"])
        page = [b for b in result["blocks"] if b["location"]["page"] == 2]
        find = lambda text: next(b for b in page if text in b["text"])
        for text in ("○ 공통 : 참여신청서 1부", "개인정보수집이용동의서 1부", "○ 기타(해당자에 한함)"):
            self.assertEqual(find(text)["outline"], ["3."], text)
        self.assertEqual((find("○ 공통")["location"]["column"], find("○ 기타")["location"]["column"]), (1, 2))
        row = find("밤, 잣, 대추")
        self.assertIsNone(row["numbering"])  # 표 행 첫 칸의 숫자 22는 번호가 아니다
        self.assertNotEqual(row["outline"][0], "4.")
        self.assertEqual(find("4. 신청·접수방법")["outline"], ["4."])

    @unittest.skipUnless(TOOLS, "poppler가 없습니다")
    def test_quoted_law_and_table_serials(self):
        notice = read_attachment(self.path("quoted"), "공정선거지원단 모집 안내.pdf")
        at = {(b["location"]["page"], b["location"].get("column"), b["location"]["line"]): b for b in notice["blocks"]}
        # 공고 제2항 안의 인용 법령 제4호. 앞 줄 법령 제3호(26줄)가 공고 제3항과 번호로 구별되지 않아 귀속을 끊었다.
        # 비울 뿐 공고 제4항(["4."])으로 올리지 않는다.
        law = at[(1, 1, 27)]
        self.assertEqual((law["numbering"], law["outline"], law.get("quoted")), ("4.", [], None))
        self.assertEqual(next(b for b in notice["blocks"] if b["text"] == "3. 채용절차")["outline"], ["3."])
        table = read_attachment(self.path("serials"), "축제 입점 공고.pdf")
        row = next(b for b in table["blocks"] if b["location"]["page"] == 20 and "음식점 주 메뉴" in b["text"])
        self.assertEqual((row["numbering"], row["outline"]), (None, []))  # [첨부서류 3] 심사표의 연번

    def test_bundle_of_forms(self):
        result = read_attachment(self.path("bundle"), "보훈수당 신청서식.zip")
        self.assertEqual((result["format"], result["status"]), ("zip", "ok"))
        self.assertEqual([(e["format"], e["status"]) for e in result["entries"]], [("hwp", "ok")] * 5)
        self.assertTrue(all(b["location"]["entry"].endswith(".hwp") for b in result["blocks"]))

    def test_extension_and_header_mismatches(self):
        """수집 첨부의 확장자·머리 불일치 5건을 모두 머리 기준으로 판독하고 표시한다."""
        for key, name, kind in (("renamed", "[붙임2] 주민의견 제출서.hwpx", "hwp"),
                                ("hwpml_birth", "안성시 장애인가정 출산지원금 지원 조례.hwp", "hwpml"),
                                ("hwpml_bath", "안성시 노인 목욕비 및 이·미용비 지원 조례.hwp", "hwpml"),
                                ("hwpml_funeral", "장사 등에 관한 법률(17215).hwp", "hwpml"),
                                ("text", "안성시 저소득가구 국민건강보험료 및 노인장기요양보험료 지원 조례.hwp", "text")):
            result = read_attachment(self.path(key), name)
            unread = "picture_text_unread" in result["flags"]  # HWPML 그림은 읽지 않으므로 그 문서는 partial
            self.assertEqual((result["format"], result["status"], result["reason"]),
                             (kind, "partial" if unread else "ok", "picture_text_unread" if unread else None), key)
            self.assertEqual(set(result["flags"]) - {"picture_text_unread"}, {"extension_mismatch"}, key)
            self.assertTrue(result["blocks"], key)
        law = read_attachment(self.path("hwpml_birth"), "x.hwp")
        self.assertEqual(next(b for b in law["blocks"] if "장애의 정도가 심한" in b["text"])["outline"], ["제4조", "1."])


_REFERENCE_FILES = {
    "주민공고문(남풍저수지).hwpx": "257826881033badb7a9cb283d4ea669640c93f758b5f102107433647475d6aaa",
    "붙임 1. 팀원 채용 공고(제2026-12호).pdf": "ee308817f6afbcfb54e57ade306f9b9582bfa5ff644e40d2a39097729e584baa",
    "붙임 2. 응시원서 및 이력서.hwp": "ef1b402498964b1f06fc4e695dfe7e73ad41a0e78ae5cdbaa438b077b7c9b1ea",
    "2026 안성청년 네트워킹 데이 참가자 모집 공고.hwpx": "d077b63c4417a1626f974c11594937d16b87bf6a06ac0b4cb9eafb21d84b3b05",
    "2026 안성청년 네트워킹 데이 참가신청서.hwpx": "cd822135a2639a5e11be603cbb32959db52b49612eb5d35d7dfe97327d59d494",
}


@unittest.skipUnless(REFERENCE.is_dir(), f"대조 원본 폴더 없음: {REFERENCE} (MYAI_ATTACHMENT_REFERENCE_DIR로 지정)")
class ReferenceExcerptTest(unittest.TestCase):
    """팀이 공식 게시글에서 대조한 원본 5개의 발췌가 어느 블록·위치에서 나오는지 확인한다."""

    def load(self, name, status=("ok", None)):
        path = REFERENCE / name
        if not path.is_file():
            self.skipTest(f"{name} 없음")
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), _REFERENCE_FILES[name])
        if name.endswith(".pdf") and not TOOLS:
            self.skipTest("poppler가 없습니다")
        result = read_attachment(path)
        self.assertEqual((result["status"], result["reason"]), status)
        locations = [json.dumps(b["location"], sort_keys=True) for b in result["blocks"]]
        self.assertEqual(len(locations), len(set(locations)), "위치가 겹치는 블록")
        return result

    def find(self, result, *parts):
        return next(b for b in result["blocks"] if all(part in b["text"] for part in parts))

    def expect(self, result, cases):
        """발췌마다 기대 위치의 블록 하나를 찾아 글자·종류·번호·outline을 같은 블록에서 단언한다."""
        blocks = {json.dumps(b["location"], sort_keys=True): b for b in result["blocks"]}
        for excerpt, kind, location, marker, outline in cases:
            block = blocks.get(json.dumps(location, sort_keys=True))
            self.assertIsNotNone(block, f"{excerpt}: {location}에 블록이 없습니다")
            self.assertIn(excerpt, block["text"], location)
            self.assertEqual((block["kind"], block["numbering"], block["outline"]), (kind, marker, outline), excerpt)

    def test_namphung_reservoir_hwpx(self):
        # 문단 12의 도면 그림은 OCR 도구가 있으면 읽고(산15-4), 없으면 그 그림만 미판독이라 partial
        result = self.load("주민공고문(남풍저수지).hwpx", ("ok", None) if OCR else ("partial", "picture_text_unread"))
        self.expect(result, [  # 원문 제3항은 "2031. 12. 31."이 아니라 "2031년 12월 31일까지"다
            ("○ 사용개시일로부터 2031년 12월 31일까지", "paragraph", {"section": 1, "paragraph": 15}, None, ["3."]),
            ("4. 열람 및 의견서 제출 기간: 2026. 11. 28. ~ 2026. 12. 12. (14일간)", "paragraph",
             {"section": 1, "paragraph": 18}, "4.", ["4."]),
            ("5. 열람장소 및 제출장소 : 안성시청 제1별관 2층 건설관리과", "paragraph", {"section": 1, "paragraph": 19}, "5.", ["5."]),
            ("남풍리 580번지 일원", "paragraph", {"section": 1, "paragraph": 11}, None, ["2."]),
        ])
        self.assertFalse(result["form"]["likely_blank"])

    def test_youth_center_recruitment_pdf(self):
        result = self.load("붙임 1. 팀원 채용 공고(제2026-12호).pdf")
        self.expect(result, [  # PDF 표 머리글은 칸으로 묶이지 않고 1쪽의 이웃한 줄(8·10줄)로 나온다
            ("- 2026.12.11. (금) 10:00 까지 도착분에 한함.", "line", {"page": 3, "line": 33}, None, ["5"]),
            ("가. 응시원서 1부 (소정양식)", "line", {"page": 4, "line": 8}, "가.", ["5", "가."]),
            ("교차 지원", "line", {"page": 1, "line": 8}, None, ["1"]),
            ("가능 여부", "line", {"page": 1, "line": 10}, None, ["1"]),
        ])

    def test_youth_center_application_hwp(self):
        result = self.load("붙임 2. 응시원서 및 이력서.hwp")
        self.expect(result, [  # 작성요령의 "5."·"⑤"를 뒤에 붙은 서식들이 물려받지 않는다
            ("4. ※ 표시가 되어 있는 응시번호란을 기재하지 않습니다.", "paragraph", {"section": 1, "paragraph": 9}, "4.", ["4."]),
            ("응시분야 관련 경험 및 경력소개서", "paragraph", {"section": 1, "paragraph": 36}, None, []),
            ("개인정보 수집 및 이용에 동의함", "paragraph", {"section": 1, "paragraph": 50}, None, []),
        ])
        self.assertEqual((result["form"]["likely_blank"], result["form"]["title"]), (True, "응시원서"))

    def test_networking_day_notice_and_form(self):
        # 문단 29의 QR 그림은 OCR해도 쓸 줄이 없다(대조표 19행 '판독 결과로 확인 불가'): 상태는 partial
        result = self.load("2026 안성청년 네트워킹 데이 참가자 모집 공고.hwpx",
                           ("partial", "ocr_unusable") if OCR else ("partial", "picture_text_unread"))
        self.expect(result, [
            ("나. 운영일시: 2026. 12. 17.(목) 19:00 ~ 21:00", "paragraph", {"section": 1, "paragraph": 13}, "나.", ["1.", "나."]),
            ("다. 운영장소", "paragraph", {"section": 1, "paragraph": 14}, "다.", ["1.", "다."]),
            ("※ 모집 결과에 따라 추가모집", "paragraph", {"section": 1, "paragraph": 27}, None, ["3.", "가."]),
            ("· 혼인관계증명서(상세) 1부", "table_cell", {"section": 1, "paragraph": 35, "table": 1, "row": 2, "col": 2,
                                                  "row_span": 1, "col_span": 1}, None, ["4."]),
        ])
        self.assertFalse(result["form"]["likely_blank"])
        form = self.load("2026 안성청년 네트워킹 데이 참가신청서.hwpx")
        self.assertTrue(form["form"]["likely_blank"])
        self.expect(form, [  # "3. 프로그램에 참여하고자 하는 이유…" 뒤 동의서는 "3."을 물려받지 않는다
            ("3. 프로그램에 참여하고자", "paragraph", {"section": 1, "paragraph": 10}, "3.", ["3."]),
            ("개인정보 수집", "table_cell", {"section": 1, "paragraph": 23, "table": 6, "row": 1, "col": 1,
                                       "row_span": 1, "col_span": 1}, None, []),
            ("수집일로부터 1년", "table_cell", {"section": 1, "paragraph": 29, "table": 7, "row": 3, "col": 2,
                                          "row_span": 1, "col_span": 1}, None, []),
        ])

    @unittest.skipUnless(TOOLS and shutil.which("tesseract") and pdf.tessdata(), "OCR 도구·kor 모델이 없습니다")
    def test_scanned_page_ocr(self):
        """글자층이 있는 3쪽을 300dpi 그림으로 바꿔 스캔본처럼 OCR한다."""
        path = REFERENCE / "붙임 1. 팀원 채용 공고(제2026-12호).pdf"
        if not path.is_file():
            self.skipTest("원본 없음")
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "page"
            subprocess.run(["pdftoppm", "-r", "300", "-f", "3", "-l", "3", "-singlefile", "-png", path, image], check=True)
            result = read_attachment(image.with_suffix(".png"))
        line = next(b for b in result["blocks"] if "도착분에 한함" in b["text"])
        self.assertEqual(line["kind"], "ocr_line")
        self.assertGreater(line["confidence"], 80)


if __name__ == "__main__":
    unittest.main()
