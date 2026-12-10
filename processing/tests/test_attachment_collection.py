import base64
import contextlib
from collections import Counter
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from processing.collection import attachments, official_web
from processing.collection.attachments import (
    CONTEXT_PATH, BrowserError, ChromeDownloader, DevToolsSocket, OutputDir, PinnedHTTPSConnection, RejectedHost,
    _plan, _sources, browser_arguments, checked_url, collect, complete, detect_format, main_private_root,
    disposition_name, go_download_url, name_format, page_media, public_address, read_manifest, summarize,
    write_manifest, zip_entries,
)
from processing.collection.gosi_notices import gosi_detail_url, parse_gosi_attachments
from processing.collection.official_web import SourceHTTPError, board_detail_url
from processing.tests.test_board_media import city_notice
from processing.tests.test_collection_media import ATTACH_ID, FILE_SN, PNG, hwpx
from processing.tests.test_gosi_notices import detail as gosi_detail
from processing.tests.test_welfare_api import detail_xml

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
CITY_URL = board_detail_url("city", "203043")
CITY_FILE = f"https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId={ATTACH_ID}&fileSn={FILE_SN}"
CITY_IMAGE = f"https://www.anseong.go.kr/common/imgView.do?attachId={ATTACH_ID}&fileSn={FILE_SN}&mode=origin"
GOSI_URL = gosi_detail_url("75365")
EVENT_API_URL = "https://www.anseong.go.kr/api/v1/event/program/list.do?currentPage=1"
EVENT_DETAIL = "https://www.anseong.go.kr/event/program/popup/detail.do?idx=11302"
THUMBNAIL = "https://www.anseong.go.kr/api/v1/event/image/view.do?attachId=FILE_1"
ROBOTS = b"User-agent: *\nDisallow: /common/\n"
JPEG = b"\xff\xd8\xff\xe0synthetic"
POSTER = "https://www.asmedia.or.kr/api/files/31/download?mimeType=img"


def course(name: str, contents: str | None = f'<p><img src="{POSTER}"></p>', dates=("2026-12-12 10:00:00",), *,
           kind: str = "edu", note: str = "") -> dict:
    """합성 미디어센터 강좌(실제 목록처럼 extend는 JSON 문자열). contents가 None이면 본문 필드가 없다."""
    extend = {"syllabuses": [{"회차": n, "일시": date, "내용": note} for n, date in enumerate(dates, 1)]}
    if contents is not None:
        extend["contents"] = contents
    return {"id": 1, "type": kind, "name": name, "extend": json.dumps(extend, ensure_ascii=False)}


def catalog(*courses) -> bytes:
    return json.dumps(list(courses), ensure_ascii=False).encode()
SMALL, LARGE = attachments.MAX_BYTES, attachments.LARGE_MAX_BYTES


def package(entries: dict[str, bytes], compression=ZIP_DEFLATED) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w", compression) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return stream.getvalue()


def ole(*streams: str, storages: tuple = (), unused: tuple = (), body: bytes = b"") -> bytes:
    """머리·FAT 섹터 하나·디렉터리 섹터 하나만 있는 최소 OLE 복합 문서(512바이트 섹터, 항목 4개까지)."""
    header = bytearray(512)
    header[0:8], header[28:30], header[30:32] = OLE, b"\xfe\xff", (9).to_bytes(2, "little")
    header[48:52] = (1).to_bytes(4, "little")  # 디렉터리는 섹터 1
    header[76:80] = (0).to_bytes(4, "little")  # FAT는 섹터 0
    header[80:512] = b"\xff" * 432
    fat = bytearray(b"\xff" * 512)
    fat[0:4], fat[4:8] = (0xFFFFFFFD).to_bytes(4, "little"), (0xFFFFFFFE).to_bytes(4, "little")
    directory = bytearray(512)
    entries = [("Root Entry", 5), *((name, 2) for name in streams), *((name, 1) for name in storages),
               *((name, 0) for name in unused)]
    for index, (name, kind) in enumerate(entries):
        encoded = (name + "\0").encode("utf-16-le")
        directory[index * 128:index * 128 + len(encoded)] = encoded
        directory[index * 128 + 64:index * 128 + 66] = len(encoded).to_bytes(2, "little")
        directory[index * 128 + 66] = kind
    return bytes(header + fat + directory) + body


def event_page(*rows) -> bytes:
    return json.dumps({"success": True, "list": list(rows)}, ensure_ascii=False).encode()


def private_root(temporary: str) -> Path:
    root = Path(temporary).resolve() / "data" / "private"
    root.parent.mkdir()
    root.mkdir(mode=0o700)
    return root


def output(test: unittest.TestCase) -> tuple[Path, OutputDir]:
    root = private_root(test.enterContext(TemporaryDirectory()))
    return root, test.enterContext(OutputDir(root / "out", root))


class FakeWeb:
    def __init__(self, responses: dict):
        self.responses = responses
        self.calls: list[str] = []
        self.limits: list[int] = []

    def __call__(self, url, received, limit):
        self.calls.append(url)
        self.limits.append(limit)
        response = self.responses.get(url, SourceHTTPError(404))
        if isinstance(response, list):
            response = response.pop(0)
        if isinstance(response, tuple):
            response, headers = response
            received.update(headers)
        if isinstance(response, BaseException):
            raise response
        return response


class FakeBrowser:
    def __init__(self, responses: dict, quit_error: Exception | None = None):
        self.responses = responses
        self.calls: list[tuple] = []
        self.closed = 0
        self.quit_error = quit_error

    def download(self, url, limit):
        self.calls.append(("download", url, limit))
        response = self.responses[url]
        if isinstance(response, list):
            response = response.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def quit(self):
        self.closed += 1
        if self.quit_error:
            raise self.quit_error


class DriverError(Exception):
    pass


class FakeDriver:
    """ChromeDownloader가 쓰는 WebDriver 부분만 흉내 낸다. 비동기 스크립트 결과는 차례로 돌려준다."""

    def __init__(self, scripts=(), content_type="text/plain"):
        self.scripts = list(scripts)
        self.content_type = content_type
        self.current_url = "data:,"
        self.gets: list[str] = []
        self.cdp: list[tuple] = []
        self.async_calls: list[tuple] = []

    def execute_cdp_cmd(self, name, params):
        self.cdp.append((name, params))

    def set_page_load_timeout(self, seconds):
        pass

    def set_script_timeout(self, seconds):
        pass

    def get(self, url):  # 문서 탐색은 DevTools 가로채기로만 한다. 불리면 시험이 실패한다.
        self.gets.append(url)

    def execute_script(self, script):
        return self.content_type

    def execute_async_script(self, script, *args):
        self.async_calls.append((script, args))
        result = self.scripts.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def quit(self):
        self.quits = getattr(self, "quits", 0) + 1


class FakeDevTools:
    """DevTools 문서 탐색 가로채기를 흉내 낸다. Page.navigate마다 그 주소(와 섞인 다른 문서)의 요청 일시 정지를 보낸다."""

    def __init__(self, driver: FakeDriver, others=()):
        self.driver = driver
        self.others = list(others)
        self.calls: list[tuple] = []
        self.sent: list[tuple] = []
        self.pending = None

    def call(self, method, params=None, on_event=lambda message: None):
        self.calls.append((method, params))
        if method == "Page.navigate":
            self.pending = params["url"]
            for number, url in enumerate([*self.others, params["url"]]):
                on_event({"method": "Fetch.requestPaused", "params": {"requestId": str(number), "request": {"url": url}}})
        return {}

    def send(self, method, params=None):
        self.sent.append((method, params))
        if method == "Fetch.fulfillRequest":
            self.driver.current_url = self.pending

    def pump(self, on_event, until, timeout):
        on_event({"method": "Page.loadEventFired", "params": {}})
        if not until():
            raise BrowserError("DevTools 응답을 기다리다 시간을 초과했습니다.")

    def close(self):
        pass


def chrome(driver: FakeDriver, devtools: FakeDevTools | None = None) -> ChromeDownloader:
    return ChromeDownloader(Path("unused"), driver=driver, devtools=devtools or FakeDevTools(driver))


def fetched(url: str, body: bytes, **extra) -> dict:
    return {"status": 200, "url": url, "type": "image/png", "disposition": None,
            "body": base64.b64encode(body).decode(), **extra}


class FormatTest(unittest.TestCase):
    def test_detects_header_and_container_marks(self):
        cases = {
            b"%PDF-1.7 synthetic": "pdf",
            ole("FileHeader", "BodyText"): "hwp",
            ole("WordDocument"): "doc",
            ole("Workbook"): "xls",
            hwpx(b"application/hwp+zip"): "hwpx",
            hwpx(b"application/zip"): "zip",
            package({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w/>"}): "docx",
            package({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<x/>"}): "xlsx",
            package({"a.txt": b"synthetic"}): "zip",
            b"PK\x03\x04broken": "zip_broken",
            PNG: "png",
            JPEG: "jpeg",
            b"GIF89a synthetic": "gif",
            b"\n<!DOCTYPE html><html><body>error</body></html>": "html",
            b"<?xml version=\"1.0\"?><HWPML>": "hwpml",
            b"": "empty",
        }
        for raw, expected in cases.items():
            with self.subTest(expected=expected, head=raw[:12]):
                self.assertEqual(detect_format(raw), expected)

    def test_error_bodies_without_html_mark_are_not_documents(self):
        # 전자정부 계열의 스크립트만 있는 오류, HTML 조각, JSON 오류는 오류 응답 형식이고 평문은 확정하지 않는다.
        for raw, expected in ((b"<script>alert('session');history.back();</script>", "html"),
                              (b"<body><h1>error</h1></body>", "html"), (b'{"error":"file not found"}', "json"),
                              (b"\r\n\r\n\xec\x95\x88\xec\x84\xb1\xec\x8b\x9c text", "text"),
                              (b'[{"code": 404}]', "json"), ("[안내] 신청서 작성 요령".encode(), "text"),
                              (b"{not json", "text"), (b"[NaN]", "text"),
                              # 너무 깊어 해석하지 못하는 JSON 모양은 오류로 멈추지 않고 판정을 유보한다(보완 대상).
                              (b"[" * 100_000 + b"]" * 100_000, "json_unchecked"),
                              (b"\x00\x01\x02binary", "unknown")):
            with self.subTest(raw=raw[:20]):
                self.assertEqual(detect_format(raw), expected)

    def test_ole_kind_comes_only_from_stream_entries_in_the_directory(self):
        self.assertEqual(detect_format(ole("WordDocument", body=b"HWP Document File")), "doc")
        self.assertEqual(detect_format(OLE + b"\x00" * 600 + b"HWP Document File"), "ole")
        self.assertEqual(detect_format(ole("WordDocument", "FileHeader")), "ole")  # 둘이 겹치면 정하지 않는다.
        # 저장소 항목이나 미사용 슬롯에 남은 이름은 형식 근거가 아니다.
        self.assertEqual(detect_format(ole(storages=("WordDocument",))), "ole")
        self.assertEqual(detect_format(ole("BodyText", unused=("FileHeader",))), "ole")

    def test_compressed_mimetype_is_never_inflated(self):
        compressed = package({"mimetype": b"application/hwp+zip"})
        # 중앙 디렉터리의 크기를 같은 작은 값으로 고친 변조 ZIP(실제로는 64KiB로 풀림)도 압축 방식만 보고 열지 않는다.
        stream = BytesIO()
        with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
            archive.writestr("mimetype", b"\0" * 65536)
            info = archive.getinfo("mimetype")
            info.compress_size = info.file_size = 19
        with patch.object(ZipFile, "open", side_effect=AssertionError("압축 항목을 열었습니다.")):
            self.assertEqual(detect_format(compressed), "zip")
            self.assertEqual(detect_format(stream.getvalue()), "zip")
        # 깨진 LZMA 등 어떤 예외도 밖으로 내보내지 않는다.
        with patch.object(attachments, "ZipFile", side_effect=RuntimeError("lzma")):
            self.assertEqual(detect_format(b"PK\x03\x04x"), "zip_broken")

    def test_zip_entries_lists_names_without_extracting(self):
        utf8 = package({"보훈수당 신청서식.hwp": b"synthetic", "b.txt": b"x"})
        with patch.object(ZipFile, "open", side_effect=AssertionError("압축 항목을 열었습니다.")):
            self.assertEqual(zip_entries(utf8), ["보훈수당 신청서식.hwp", "b.txt"])
        # UTF-8 표시 없이 CP949로 적힌 이름(오래된 압축 도구)은 되돌려 읽는다. 자리 표시 `ab`를 같은 길이의 `가`로 바꾼다.
        legacy = package({"ab.hwp": b"z"}).replace(b"ab.hwp", "가.hwp".encode("cp949"))
        self.assertEqual(zip_entries(legacy), ["가.hwp"])
        self.assertIsNone(zip_entries(b"PK\x03\x04broken"))

    def test_reads_extension_from_board_label_and_response_header(self):
        self.assertEqual(name_format("합성안내.HWPX [1 KByte]"), "hwpx")
        self.assertEqual(name_format("포스터.JPG"), "jpeg")
        self.assertEqual(name_format("공고문(추가).hwp.hwp"), "hwp")
        for name in (None, "", "확장자 없음", ".hwp", "이상한.확장자"):
            self.assertIsNone(name_format(name))
        self.assertEqual(disposition_name('attachment; filename="%ED%8F%AC%EC%8A%A4%ED%84%B0+1.jpg"'), "포스터 1.jpg")
        self.assertEqual(disposition_name("attachment; filename*=UTF-8''%EA%B3%B5%EA%B3%A0.pdf"), "공고.pdf")
        latin1 = "공고문.hwpx".encode("utf-8").decode("latin-1")
        self.assertEqual(disposition_name(f'attachment; filename="{latin1}"'), "공고문.hwpx")
        self.assertIsNone(disposition_name(None))


class PageMediaTest(unittest.TestCase):
    def test_media_center_poster_comes_from_the_one_course_matching_title_and_date(self):
        url = attachments.ASMEDIA_CATALOG_URL
        raw = catalog(course("(원데이) 가족 더빙"), course("영상 교육"), course("영상교육"), course("(원데이)"),
                      course("바뀐 그림", "<img src='https://evil.example/a.png'>"), course("그림 없음", "<p>글</p>"),
                      course("두 표기", f"<img src='{POSTER.replace('=', '&#61;')}'><img src=\"{POSTER}\">"),
                      course("동명", dates=("2025-01-03 10:00:00",)), course("동명"), course("체험", kind="experience"),
                      course("다음 주", dates=("2026-12-19 10:00:00",), note="2026년 12월 12일까지 사전 과제 제출"),
                      course("본문 없음", None), {"id": 1, "type": "edu", "name": "회차 없음", "extend": '{"contents": ""}'})
        on_day = ["2026-12-12"]
        poster = ("asmedia-edu", [{"kind": "image", "source_url": POSTER, "label": None}], None)
        self.assertEqual(page_media(url, raw, title="가족 더빙!", dates=on_day), poster)
        # 공지가 센터 강좌 주소를 적었으면 제목으로 고른 강좌의 종류·번호와 같아야 한다.
        self.assertEqual(page_media(url, raw, title="가족 더빙!", dates=on_day, links=[("edu", "1")]), poster)
        for links in ([("experience", "1")], [("edu", "2")], [("edu", "1"), ("edu", "3")]):
            with self.subTest(links=links), self.assertRaisesRegex(ValueError, "강좌 주소"):
                page_media(url, raw, title="가족 더빙", dates=on_day, links=links)
        # 작은따옴표·문자 참조로 적힌 같은 주소는 한 번만 받는다. 본문 그림이 없으면 첨부 0건이다.
        self.assertEqual([item["source_url"] for item in page_media(url, raw, title="두 표기", dates=on_day)[1]], [POSTER])
        self.assertEqual(page_media(url, raw, title="그림 없음", dates=on_day)[1], [])
        # 날짜는 회차 일시만 본다(설명 속 날짜 제외). 같은 이름이 둘이면 한쪽만 날짜가 맞아도 고르지 않는다.
        failures = [("가족 더빙", ["2025-12-12"], "회차 일시"), ("가족 더빙", [], "회차 일시"), ("영상 교육", on_day, "2개"),
                    ("없는 강좌", on_day, "0개"), ("", on_day, "0개"), ("바뀐 그림", on_day, "형식이 바뀌었습니다"),
                    ("동명", on_day, "2개"), ("체험", on_day, "교육 강좌가 아닙니다"), ("다음 주", on_day, "회차 일시"),
                    ("본문 없음", on_day, "상세 형식"), ("회차 없음", on_day, "상세 형식")]
        for title, dates, message in failures:
            with self.subTest(title=title, dates=dates), self.assertRaisesRegex(ValueError, message):
                page_media(url, raw, title=title, dates=dates)
        with self.assertRaisesRegex(ValueError, "강좌 목록 형식"):
            page_media(url, b'{"list": []}', title="가족 더빙", dates=on_day)
        # 수집기가 만든 그 주소만 강좌 목록으로 읽는다. 종류와 같은 이름의 호스트는 그 종류가 아니다.
        self.assertEqual([attachments.page_kind(u) for u in (url, url + "&page=2", "https://asmedia-edu/x")],
                         ["asmedia-edu", "www.asmedia.or.kr", "기타 호스트"])
        self.assertEqual(attachments.notice_dates(["2026. 12. 12.(토) 10:00", "2026년 1월 3일", "2026-02-30", "12월"]),
                         ["2026-01-03", "2026-12-12"])

    def test_board_page_uses_existing_media_parser(self):
        parser, items, failure = page_media(CITY_URL, city_notice())
        self.assertEqual((parser, failure), ("city", None))
        self.assertEqual([(item["kind"], item["label"]) for item in items],
                         [("image", None), ("attachment", "합성안내.hwpx [1 KByte]")])
        self.assertEqual(items[1]["source_url"], CITY_FILE)

    def test_rejection_by_an_existing_parser_is_never_replaced_by_generic_extraction(self):
        # 형식 차이·다른 게시물·다른 게시판 모두 예외(parse_failed)다. 번호를 마크업과 따로 확인할 수 없어 대신 뽑지 않는다.
        drifted = city_notice().replace(b'<div class="view_cont">', b'<div class="view_cont"><svg></svg>')
        for url, raw in ((CITY_URL, drifted), (board_detail_url("city", "203044"), city_notice()),
                         (CITY_URL, city_notice(view=None)), (GOSI_URL, gosi_detail(body="<em>합성</em>").encode())):
            with self.subTest(url=url), self.assertRaises(ValueError):
                page_media(url, raw)

    def test_generic_links_use_edu_context_and_gosi_download_script(self):
        html = (f"<a href=\"#\" onclick=\"fn_egov_downFile('{ATTACH_ID}', '{FILE_SN}'); return false;\">가.pdf</a>"
                "<a href=\"javascript:goDownload('공고.hwpx', '공고_1@x.hwpx', '/up/2026')\">공고.hwpx</a>"
                "<a href=\"javascript:goDownload('a%41.hwp', 'x', '/y')\">위험</a><a href=\"/other\">무관</a>").encode()
        _, items, _ = page_media("https://www.anseong.go.kr/edu/portal/other/view.do?idx=1", html)
        self.assertEqual(items[0]["source_url"],
                         f"https://www.anseong.go.kr/edu/cmm/fms/FileDown.do?atchFileId={ATTACH_ID}&fileSn={FILE_SN}")
        self.assertEqual(items[1]["source_url"], "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm="
                         "%EA%B3%B5%EA%B3%A0.hwpx&sys_file_nm=%EA%B3%B5%EA%B3%A0_1@x.hwpx&file_path=/up/2026")
        # 브라우저가 javascript: 주소를 실행하며 바꾸는 글자(%·역슬래시·제어 문자)가 있으면 주소를 만들지 않는다.
        self.assertEqual((items[2]["label"], items[2]["source_url"]), ("위험", None))
        self.assertEqual(len(items), 3)

    def test_go_download_arguments_match_browser_encode_uri(self):
        url = go_download_url(("모집 공고.hwpx", "모집 공고_qU@ADe_1.hwpx", "/ntishome/file/upload/ofr/ofr/20261117"))
        self.assertEqual(url, "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=%EB%AA%A8%EC%A7%91"
                              "%20%EA%B3%B5%EA%B3%A0.hwpx&sys_file_nm=%EB%AA%A8%EC%A7%91%20%EA%B3%B5%EA%B3%A0_qU@ADe_1"
                              ".hwpx&file_path=/ntishome/file/upload/ofr/ofr/20261117")
        for bad in ("a%20b", "a\\b", "a\tb", "a\nb"):
            with self.subTest(bad=bad):
                self.assertIsNone(go_download_url((bad, "x", "/y")))

    def test_gosi_link_outside_strict_charset_is_resolved_from_its_own_arguments(self):
        # 같은 표시 이름의 두 링크도 각자 자기 인자로 주소를 만든다(이름으로 대조하지 않는다).
        files = (("안내.hwpx", "a@2026.hwpx", "/up"), ("안내.hwpx", "b@2026.hwpx", "/up"), ("공고.hwpx", "공고_1.hwpx", "/up"))
        parser, items, _ = page_media(GOSI_URL, gosi_detail(files=files).encode())
        self.assertEqual(parser, "gosi")
        self.assertEqual([(item["source_url"], item.get("url_source")) for item in items], [
            (go_download_url(files[0]), "script_arguments"), (go_download_url(files[1]), "script_arguments"),
            (parse_gosi_attachments(gosi_detail(files=files), notice_id="75365")[2]["source_url"], None)])

    def test_gosi_page_without_title_is_not_zero_attachments(self):
        parser, items, failure = page_media(GOSI_URL, gosi_detail().encode())
        self.assertEqual((parser, failure), ("gosi", None))
        self.assertEqual(items, [{key: item[key] for key in ("kind", "source_url", "label")}
                                 for item in parse_gosi_attachments(gosi_detail(), notice_id="75365")])
        # 없는(삭제된) 고시는 빈 제목 화면을 HTTP 200으로 준다. 첨부 0건이 아니라 확인 실패다.
        with self.assertRaisesRegex(ValueError, "제목이 없습니다"):
            page_media(GOSI_URL, gosi_detail(title="", files=()).encode())

    def test_welfare_page_reads_archived_forms(self):
        form = ("<basfrmList><wlfareInfoDtlCd>040</wlfareInfoDtlCd><wlfareInfoReldNm>신청서식.zip</wlfareInfoReldNm>"
                "<wlfareInfoReldCn>https://www.bokjiro.go.kr/ssis-tbu/CmmFileUtil/siteQnaInfoDownload.do?"
                "atcflId=1&amp;atcflSn=1</wlfareInfoReldCn></basfrmList>")
        url = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        parser, items, _ = page_media(url, detail_xml("WLF00000915", form))
        self.assertEqual((parser, items), ("welfare-api", [{
            "kind": "attachment", "label": "신청서식.zip",
            "source_url": "https://www.bokjiro.go.kr/ssis-tbu/CmmFileUtil/siteQnaInfoDownload.do?atcflId=1&atcflSn=1"}]))
        with self.assertRaises(ValueError):  # 원문 주소의 서비스 ID와 보관 상세가 다르면 받지 않는다.
            page_media(url.replace("915", "916"), detail_xml("WLF00000915", form))

    def test_event_detail_checks_requested_idx(self):
        raw = json.dumps({"idx": 11302, "title": "합성 행사", "attachId": "c" * 64, "attachFileSn": FILE_SN}).encode()
        _, items, _ = page_media(EVENT_DETAIL, raw)
        self.assertEqual(items[0]["source_url"],
                         f"https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId={'c' * 64}&fileSn={FILE_SN}")
        for bad in ({"idx": 11303, "title": "다른 행사", "attachId": "c" * 64}, {"idx": 11302, "title": ""}, {}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                page_media(EVENT_DETAIL, json.dumps(bad).encode())

    def test_event_api_rows(self):
        row = {"IDX": 7, "TITLE": "합성  행사", "ATTACH_ID": "FILE_1", "THUMBNAIL": THUMBNAIL}
        _, items, note = page_media(EVENT_API_URL, event_page(), title="합성 행사", event_rows=[row])
        self.assertEqual(items, [{"kind": "attachment", "source_url": THUMBNAIL, "label": None}])
        self.assertIn("전체 쪽", note)  # 원문 쪽이 아니라 보관 전체에서 찾았다는 표시
        _, items, note = page_media(EVENT_API_URL, event_page({**row, "ATTACH_ID": None}), title="합성 행사")
        self.assertEqual((items, note), ([], None))
        _, items, _ = page_media(EVENT_API_URL, event_page(row, {**row, "IDX": 8}), title="합성 행사")
        self.assertEqual(items, [{"kind": "attachment", "source_url": THUMBNAIL, "label": None}])
        with self.assertRaises(ValueError):
            page_media(EVENT_API_URL, event_page(row, {**row, "IDX": 8, "ATTACH_ID": None}), title="합성 행사")
        with self.assertRaises(ValueError):
            page_media(EVENT_API_URL, event_page(row), title="합성 행사",
                       event_rows=[row, {**row, "IDX": 9, "ATTACH_ID": "FILE_2", "THUMBNAIL": THUMBNAIL + "2"}])

    def test_generic_page_finds_direct_images_and_file_links_but_not_decorations(self):
        page = "https://reservation.anseong.go.kr/index.do?menu_id=0008&seq=110"
        html = ("<header><img src='/data/logo_main.png'><a href='/docs/site_guide.pdf'>이용 안내</a></header>"
                "<div id='gnb'><ul><li><a href='/docs/menu.pdf'>메뉴</a></li></ul></div><img class='nav' src='/images/x.gif'>"
                "<img src='/images/website/main/ans_logo2.png'><img src='https://map0.daumcdn.net/map_2d/1/2.png'>"
                "<img src='/common/img/common/btn_twitter.png'><img src='/common/img/KOGL/new_img_opentype04.png'>"
                "<div class='board'><img src='/data/upload/board/notice/20261103/poster_12월 예약.jpg' alt='12월 이용 예약'>"
                "<a href='/data/upload/board/notice/guide.pdf'>이용 안내.pdf</a><a href='/notice/list.do'>목록</a>"
                "<a href='/upload/images/notice.pdf'>공고문.pdf</a><a href='/upload/images/btn_more.png'>더보기</a>"
                "<a href='https://other.example/a.pdf'>외부</a><img src='https://[bad/x.png'></div>"
                "<div class='footer'><div><a href='/docs/site_policy.pdf'>개인정보처리방침</a></div></div>"
                "<a href='/data/upload/after.hwp'>붙임.hwp</a>").encode()
        parser, items, _ = page_media(page, html)
        self.assertEqual(parser, "generic")
        # 머리·메뉴·꼬리 영역은 보지 않고, 문서 링크에는 이미지 장식 규칙(/images/ 폴더 등)을 쓰지 않는다.
        self.assertEqual([(item["kind"], item["source_url"], item["label"]) for item in items], [
            ("image", "https://reservation.anseong.go.kr/data/upload/board/notice/20261103/poster_12%EC%9B%94%20%EC%98%88"
                      "%EC%95%BD.jpg", "12월 이용 예약"),
            ("attachment", "https://reservation.anseong.go.kr/data/upload/board/notice/guide.pdf", "이용 안내.pdf"),
            ("attachment", "https://reservation.anseong.go.kr/upload/images/notice.pdf", "공고문.pdf"),
            ("attachment", "https://reservation.anseong.go.kr/data/upload/after.hwp", "붙임.hwp")])


    def test_hidden_subtrees_give_no_candidates_or_label_text(self):
        page = "https://reservation.anseong.go.kr/index.do?menu_id=0008&seq=110"
        html = ("<div class='board'><a href='/data/upload/a.pdf'>공개<span hidden>숨긴표기</span>.pdf</a>"
                "<template><a href='/data/upload/inner.pdf'>서식 내부</a></template>"
                "<div style='display: none'><img src='/data/upload/hidden.jpg' alt='숨김'></div>"
                "<p aria-hidden='true'><a href='/data/upload/aria.hwp'>보조</a></p><img hidden src='/data/upload/h.png'>"
                "<div style='display: /* 설명 */ none'><a href='/data/upload/comment.pdf'>주석</a></div>"
                "<template/><a href='/data/upload/selfclosed.pdf'>자체 닫힘</a></template>"
                "<div style='--display:none'><a href='/data/upload/visible.hwp'>보임</a></div>"
                "<div style=\"--x:'/*';display:none;--y:'*/'\"><a href='/data/upload/quoted.pdf'>따옴표</a></div>"
                "<a href='/data/upload/b.hwp'>붙임<script>var 비밀 = 1;</script></a></div>").encode()
        _, items, _ = page_media(page, html)
        self.assertEqual([(item["source_url"], item["label"]) for item in items], [
            ("https://reservation.anseong.go.kr/data/upload/a.pdf", "공개.pdf"),
            ("https://reservation.anseong.go.kr/data/upload/visible.hwp", "보임"),
            ("https://reservation.anseong.go.kr/data/upload/b.hwp", "붙임")])

    def test_arthall_tab_panels_opened_by_page_script_give_candidates(self):
        # 아트홀 공연 상세의 탭 본문은 display:none으로 오지만 페이지 스크립트가 첫 탭을 바로 열고 나머지는 탭을 누르면 연다.
        page = "https://www.anseong.go.kr/arthall/concert/view.do?idx=3389&mId=0202010100"
        image = "/common/imgView.do?attachId={}&fileSn=f&mode=originView"
        html = (f"<div id='tap_wrapper1' class='mT30 tap_wrapper' style='display: none;'>"
                f"<img src='{image.format('detail')}' alt='상세페이지'>"
                f"<div style='display: none'><img src='{image.format('inner')}'></div></div>"
                f"<div class='tap_wrapper' hidden><img src='{image.format('hidden')}'></div>"
                f"<div class='tap_wrapper' aria-hidden='true'><img src='{image.format('aria')}'></div>"
                f"<div id='tap_wrapper' style='display: none'><img src='{image.format('id')}'></div>"
                f"<span class='tap_wrapper' style='display: none'><img src='{image.format('span')}'></span>").encode()
        _, items, _ = page_media(page, html)
        self.assertEqual([(item["source_url"], item["label"]) for item in items],
                         [(f"https://www.anseong.go.kr{image.format('detail')}", "상세페이지")])
        # 공연 상세가 아닌 페이지의 같은 표기는 예외로 보지 않는다.
        for other in ("https://www.anseong.go.kr/arthall/concert/list.do?mId=0202010100",
                      "https://reservation.anseong.go.kr/index.do?menu_id=0008&seq=110"):
            with self.subTest(page=other):
                self.assertEqual(page_media(other, html)[1], [])

    def test_a_new_link_closes_a_self_closed_link_like_a_browser(self):
        page = "https://reservation.anseong.go.kr/index.do?menu_id=0008&seq=110"
        _, items, _ = page_media(page, b'<a href="/a.pdf"/><a href="/b.pdf">B</a>')
        self.assertEqual([(item["source_url"], item["label"]) for item in items], [
            ("https://reservation.anseong.go.kr/a.pdf", None), ("https://reservation.anseong.go.kr/b.pdf", "B")])

    def test_link_regressions_against_develop_are_fixed(self):
        page = "https://reservation.anseong.go.kr/index.do?menu_id=0008&seq=110"
        base = "https://reservation.anseong.go.kr"
        cases = [
            (b'<a href="/a.pdf"/>', [(f"{base}/a.pdf", None)]),  # 문서가 열린 링크로 끝남
            (b'<a hidden href="/a.pdf"/><a href="/b.pdf">B</a>', [(f"{base}/b.pdf", "B")]),  # 숨긴 링크 뒤의 새 링크
            ("<div style=\"font-family:O\\'Brien;display:none\"><a href='/a.pdf'>A</a></div>".encode(), []),
        ]
        for html, expected in cases:
            with self.subTest(html=html):
                _, items, _ = page_media(page, html)
                self.assertEqual([(item["source_url"], item["label"]) for item in items], expected)

def document(*sources) -> bytes:
    return json.dumps({"data": {
        "notices": [{"event_id": f"e{n}", "title": f"공지{n}", "source_version_ids": [version]}
                    for n, (_, version) in enumerate(sources)],
        "sources": [{"document_version_id": version, "document_id": f"d{version}", "official_url": url,
                     "title": "합성 행사"} for url, version in sources],
    }}).encode()


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.root, self.out = output(self)
        self.archive = self.root.parent.parent / "event-archive"
        self.archive.mkdir()
        (self.archive / "page-1.json").write_bytes(event_page(
            {"IDX": 7, "TITLE": "합성 행사", "ATTACH_ID": "FILE_1", "THUMBNAIL": THUMBNAIL}))

    def run_collect(self, web, *sources, extra=(), sleep=lambda _: None, out=None):
        out = out or self.out
        collect(out, lambda: document(*sources), event_archive=self.archive, extra_urls=list(extra), fetch=web,
                sleep=sleep)
        return read_manifest(out)

    def new_out(self, name: str) -> OutputDir:
        return self.enterContext(OutputDir(self.root / name, self.root))

    def test_collects_each_page_and_file_once_with_manifest(self):
        gosi = gosi_detail()
        gosi_file = parse_gosi_attachments(gosi, notice_id="75365")[0]["source_url"]
        road = "https://www.anseong.go.kr/depart/roadConstruction/view.do?idx=1&mId=0901020300&state=2"
        extra = gosi_detail_url("75366")
        extra_html = gosi_detail("75366", files=(("큰파일.pdf", "큰파일_1.pdf", "/up"),))
        extra_file = parse_gosi_attachments(extra_html, notice_id="75366")[0]["source_url"]
        same_bytes = hwpx(b"application/hwp+zip")
        web = FakeWeb({
            "https://www.anseong.go.kr/robots.txt": ROBOTS,
            CITY_URL: city_notice(),
            CITY_FILE: [ValueError("www.anseong.go.kr 응답을 받지 못했습니다."),
                        (same_bytes, {"content-disposition": 'attachment; filename="a.hwpx"'})],
            GOSI_URL: gosi.encode(),
            gosi_file: same_bytes,
            extra: extra_html.encode(),
            extra_file: (ValueError("eminwon.anseong.go.kr 응답이 허용 크기를 초과했습니다."),
                         {"content-length": "99999999"}),
            THUMBNAIL: b"<html><body>error</body></html>",
            # 역슬래시로 호스트 해석이 갈리는 범용 링크는 요청하지 않는다.
            road: b'<a href="https://evil.example\\@www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=x">x.pdf</a>',
        })
        rows = self.run_collect(web, (CITY_URL, "v1"), (CITY_URL, "v2"), (GOSI_URL, "v3"),
                                ("https://www.utic.go.kr/guide/x.do", "v4"), (road, "v5"), (EVENT_API_URL, "v6"),
                                extra=[extra])
        files = sorted(path.name for path in (self.root / "out" / "files").iterdir())
        report = summarize(rows, [hashlib.sha256(same_bytes).hexdigest(), "0" * 64])

        self.assertEqual(web.calls.count(CITY_URL), 1)
        self.assertEqual(web.calls.count(CITY_FILE), 2)  # 연결 실패 뒤 한 번 다시 요청
        self.assertFalse(any("evil" in call for call in web.calls))
        self.assertEqual([(row["event_id"], row["attachment_index"], row.get("kind"), row["status"]) for row in rows], [
            ("e0", 1, "image", "skipped_robots"), ("e0", 2, "attachment", "saved"),
            ("e1", 1, "image", "skipped_robots"), ("e1", 2, "attachment", "saved"),
            ("e2", 1, "attachment", "saved"), ("e3", None, None, "page_skipped_host"),
            ("e4", 1, "attachment", "rejected_url"), ("e5", 1, "attachment", "failed"),
            (None, 1, "attachment", "too_large")])
        saved = [row for row in rows if row["status"] == "saved"]
        self.assertEqual(files, [f"{saved[0]['sha256']}.hwpx"])
        self.assertEqual({row["final_url"] for row in saved}, {CITY_FILE, gosi_file})
        self.assertEqual(saved[0]["server_filename"], "a.hwpx")
        self.assertEqual((rows[-1]["bytes"], rows[-2]["format_by_header"]), (99999999, "html"))
        self.assertEqual([(row["robots"], row["fetch_method"]) for row in rows[:5]], [
            ("disallowed", None), ("allowed", "http"), ("disallowed", None), ("allowed", "http"),
            ("unavailable", "http")])  # eminwon robots.txt를 받지 못하면 규칙 없이 받는다.
        self.assertEqual(rows[4]["personal_data_suspected"], True)  # 고시·공고 첨부는 기본으로 의심
        self.assertEqual(report["saved_items_by_stage"], {"http": 1})  # 고시 첨부(의심)는 건수로만 따로 센다.
        self.assertEqual(report["personal_file_rows_by_kind_status"], {"attachment:saved": 1, "attachment:too_large": 1})
        self.assertEqual(report["expected"], {hashlib.sha256(same_bytes).hexdigest(): 3, "0" * 64: 0})
        # 판독 도구(tools/read_all.py)가 쓰는 필드는 그대로 남는다.
        for key in ("status", "file", "sha256", "bytes", "format_by_header", "format_by_extension", "server_filename",
                    "label", "kind", "event_id", "document_version_id", "personal_data_suspected"):
            self.assertIn(key, saved[0])

    def test_posts_the_notice_text_points_to_are_collected_for_that_notice(self):
        gosi = gosi_detail()
        gosi_file = parse_gosi_attachments(gosi, notice_id="75365")[0]["source_url"]
        own = "https://www.anseong.go.kr/portal/bbs/view.do?mId=0501010000&bIdx=203043&ptIdx=16"  # 원문, 인자 순서만 다름
        raw = json.loads(document((CITY_URL, "v1")))
        raw["data"]["notices"][0]["evidence"] = [{"quote": (
            f"공고문 확인 후 신청({GOSI_URL.replace('&', '&amp;amp;')}). 원문 {own}, "
            f"다시 {GOSI_URL.replace('&', '&amp;')} 안내 https://www.utic.go.kr/guide/x.do "
            "https://www.anseong.go.kr/x.do")}]
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG,
                       GOSI_URL: gosi.encode(), gosi_file: hwpx(b"application/hwp+zip")})

        fetch_document = lambda: json.dumps(raw).encode()
        summary = collect(self.out, fetch_document, event_archive=self.archive, fetch=web, sleep=lambda _: None)
        rows = read_manifest(self.out)

        # 가리킨 고시 글의 첨부가 그 공지의 줄로 남는다. 자기 원문·외부 누리집·첨부를 읽을 줄 모르는 주소는 따라가지 않는다.
        self.assertEqual([(row["origin"], row["event_id"], row["document_version_id"], row["official_url"],
                           row["status"]) for row in rows], [
            ("public", "e0", "v1", CITY_URL, "skipped_robots"), ("public", "e0", "v1", CITY_URL, "saved"),
            ("linked", "e0", None, GOSI_URL, "saved")])
        self.assertEqual(web.calls.count(GOSI_URL), 1)  # 두 번 적힌 같은 주소는 한 묶음
        self.assertFalse(any(call in (own, "https://www.anseong.go.kr/x.do") or "utic" in call for call in web.calls))
        self.assertEqual(summary["linked_over_limit"], 0)

        # 가리킨 게시글을 고르기 전 판이 끝낸 폴더(스냅숏에 규칙 번호가 없고 linked 줄도 없음)는 끝난 폴더로 남는다.
        snapshot = json.loads((self.root / "out" / "snapshot.json").read_bytes())
        self.assertEqual(snapshot.pop("entry_rules"), 3)
        self.out.write(None, "snapshot.json", json.dumps(snapshot).encode())
        write_manifest(self.out, [row for row in rows if row["origin"] != "linked"])
        manifest = (self.root / "out" / "manifest.jsonl").read_bytes()
        with self.assertRaisesRegex(ValueError, "이미 끝난"):
            collect(self.out, fetch_document, event_archive=self.archive, fetch=web, sleep=lambda _: None)
        self.assertEqual((self.root / "out" / "manifest.jsonl").read_bytes(), manifest)
        # 이 판이 모르는 규칙 번호로 시작한 폴더에는 쓰지 않는다(아는 규칙으로 줄을 덧붙이지 않는다).
        for unknown in (4, 0, True, "2"):
            self.out.write(None, "snapshot.json", json.dumps({**snapshot, "entry_rules": unknown}).encode())
            with self.subTest(entry_rules=unknown), self.assertRaisesRegex(ValueError, "모르는 묶음 규칙"):
                collect(self.out, fetch_document, event_archive=self.archive, fetch=web, sleep=lambda _: None)
            self.assertEqual((self.root / "out" / "manifest.jsonl").read_bytes(), manifest)

    def test_media_center_notices_add_the_poster_of_their_course(self):
        raw = json.loads(document((CITY_URL, "v1"), (CITY_URL, "v2"), (CITY_URL, "v3"), (CITY_URL, "v4")))
        notices = raw["data"]["notices"]
        for notice, title in zip(notices, ("가족 더빙", "가족  더빙!", "다른 강좌", "가족 더빙")):
            notice.update(title=title, application_method={"value": "안성미디어센터 누리집(WWW.ASMEDIA.OR.KR) 신청"},
                          occurrences={"knowledge": "known", "value": ["2026. 12. 12.(토) 10:00~12:00"]})
        notices[3]["evidence"] = ["HTTPS://WWW.ASMEDIA.OR.KR/APP/EXPERIENCE/VIEW/658"]  # 제목은 같아도 다른 강좌
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG,
                       attachments.ASMEDIA_CATALOG_URL: catalog(course("(원데이) 가족 더빙")), POSTER: PNG})
        fetch_document = lambda: json.dumps(raw).encode()

        collect(self.out, fetch_document, event_archive=self.archive, fetch=web, sleep=lambda _: None)
        rows = [row for row in read_manifest(self.out) if row["origin"] == "asmedia"]

        # 미디어센터를 적은 공지마다 강좌 포스터 묶음이 하나 붙는다. 강좌를 하나로 못 정하면 사유와 함께 parse_failed다.
        self.assertEqual([(row["event_id"], row["attachment_index"], row["status"], row.get("source_url"))
                          for row in rows],
                         [("e0", 1, "saved", POSTER), ("e1", 1, "saved", POSTER), ("e2", None, "parse_failed", None),
                          ("e3", None, "parse_failed", None)])
        self.assertIn("0개", rows[2]["reason"])
        self.assertIn("강좌 주소", rows[3]["reason"])
        # 보고서는 강좌 목록을 그 종류로, 포스터는 센터 호스트로 센다.
        report = attachments.summarize(read_manifest(self.out))
        self.assertEqual((report["pages_by_board"]["asmedia-edu"], report["page_failures"]["parse_failed:asmedia-edu"]),
                         (1, 2))
        # 옛 줄(같은 이름의 외부 호스트 원문, 다른 원문이 가리킨 센터 파일)은 종전대로 기타 호스트로 센다.
        self.assertEqual([attachments._host(POSTER, True), attachments._host(POSTER),
                          attachments._host("https://asmedia-edu/x", True),
                          attachments._board_label({"official_url": "https://asmedia-edu/x", "board": "asmedia-edu"})],
                         ["www.asmedia.or.kr", "기타 호스트", "기타 호스트", "기타 호스트"])
        self.assertEqual((rows[0]["board"], rows[0]["format_by_header"], rows[0]["robots"], rows[0]["notice_dates"]),
                         ("asmedia-edu", "png", "unavailable", ["2026-12-12"]))
        self.assertEqual((web.calls.count(attachments.ASMEDIA_CATALOG_URL), web.calls.count(POSTER)), (1, 1))
        self.assertTrue(rows[0]["page_file"].endswith(".json"))  # 강좌 목록을 폴더에 고정해 이어 받을 때도 쓴다.
        snapshot = json.loads((self.root / "out" / "snapshot.json").read_bytes())
        self.assertEqual(snapshot["entry_rules"], 3)

        # 미디어센터 묶음을 고르기 전 규칙(2)으로 시작해 끝낸 폴더에는 그 묶음을 덧붙이지 않는다.
        self.out.write(None, "snapshot.json", json.dumps({**snapshot, "entry_rules": 2}).encode())
        write_manifest(self.out, [row for row in read_manifest(self.out) if row["origin"] != "asmedia"])
        with self.assertRaisesRegex(ValueError, "이미 끝난"):
            collect(self.out, fetch_document, event_archive=self.archive, fetch=web, sleep=lambda _: None)

    def test_media_center_files_are_allowed_only_for_the_chosen_course_poster(self):
        # 다른 원문이 센터 파일을 가리키면 받지 않는다(옛 폴더의 수집 범위를 넓히지 않는다).
        guide = "https://www.asmedia.or.kr/forms/guide.pdf"
        web, downloads = FakeWeb({guide: JPEG}), {}
        attachments._fetch_items([{"kind": "attachment", "source_url": guide, "label": None}], downloads, {}, web,
                                 self.out, lambda _: None, lambda _: None)
        self.assertEqual((downloads[guide]["status"], web.calls), ("skipped_host", []))
        # 포스터는 HTTP로만 다시 받는다. 브라우저 보완이 센터 이름 해석에 기대지 않게 한다.
        poster = {"attachment_index": 1, "source_url": POSTER, "origin": "asmedia", "fetch_method": "http"}
        self.assertEqual(_plan({**poster, "status": "failed", "retryable": True}), ("http", SMALL))
        self.assertIsNone(_plan({**poster, "status": "failed", "reason": "HTTP 403"}))
        self.assertIsNone(_plan({**poster, "status": "skipped_robots", "robots": "disallowed"}))
        self.assertIsNone(_plan({**poster, "origin": "public", "status": "failed", "retryable": True}))
        self.assertNotIn(attachments.ASMEDIA_HOST, attachments.FILE_HOSTS)  # 브라우저가 미리 이름을 해석하는 호스트

    def test_media_center_list_is_requested_only_by_folders_that_read_its_robots(self):
        catalog_url, archives, log = attachments.ASMEDIA_CATALOG_URL, {}, lambda _: None
        web = FakeWeb({catalog_url: b"[]", CITY_URL: b"[1]"})
        # 규칙 1·2 폴더(센터 robots 없음)는 --extra-url로 강좌 목록을 적어도 전처럼 요청하지 않는다.
        old = attachments._page(catalog_url, self.out, {"www.anseong.go.kr": None}, web, lambda _: None, archives, log)
        self.assertEqual((old["status"], old["board"], web.calls), ("page_skipped_host", "www.asmedia.or.kr", []))
        new = attachments._page(catalog_url, self.out, {attachments.ASMEDIA_HOST: None}, web, lambda _: None, archives, log)
        self.assertEqual((new["status"], new["board"], new["file"].rsplit(".", 1)[1]), ("fetched", "asmedia-edu", "json"))
        # 배열로 시작하는 다른 원문은 전처럼 .html로 남는다.
        city = attachments._page(CITY_URL, self.out, {"www.anseong.go.kr": None}, web, lambda _: None, archives, log)
        self.assertEqual(city["file"].rsplit(".", 1)[1], "html")

    def test_media_center_mentions_and_course_addresses_need_the_center_host(self):
        no, site = (False, []), (True, [])
        cases = {
            # 스킴 없는 글: 다른 호스트·주소·전자우편의 이어진 부분은 센터가 아니다.
            "notasmedia.or.kr/app/edu/view/1 안내": no,
            "x.asmedia.or.kr/app/edu/view/2 www.asmedia.or.kr.evil/app/edu/view/3": no,
            "교육.asmedia.or.kr/app/edu/view/7": no,
            "example.org/archive/asmedia.or.kr/app/edu/view/1 example.org/a/(asmedia.or.kr/app/edu/view/4)": no,
            "example.org/안내/www.asmedia.or.kr/app/edu/view/1 문의 info@asmedia.or.kr": no,
            "신청(www.asmedia.or.kr)": site, "신청 (WWW.ASMEDIA.OR.KR).": site, "[www.asmedia.or.kr]에서 신청": site,
            "신청:www.asmedia.or.kr, 전화": site, "누리집 asmedia.or.kr에서": site, "방문/www.asmedia.or.kr": site,
            "-www.asmedia.or.kr/app/edu/view/7": (True, [("edu", "7")]),  # 줄머리 하이픈
            "신청 URL(www.asmedia.or.kr/app/edu/view/7)": (True, [("edu", "7")]),
            "a-www.asmedia.or.kr/app/edu/view/7": no,
            "example.org:8443/archive/www.asmedia.or.kr/app/edu/view/7": no,
            "안성시.kr/안내/www.asmedia.or.kr/app/edu/view/7 192.168.0.1/a/www.asmedia.or.kr 안성.한국/www.asmedia.or.kr": no,
            "1.홈페이지/www.asmedia.or.kr": site,
            "12.25/www.asmedia.or.kr": site,
            "1.2.3.4.5/www.asmedia.or.kr": site,
            "v1.2.3.4/www.asmedia.or.kr": site,
            "(www.anseong.go.kr/portal)/(www.asmedia.or.kr/app/edu/view/7)": (True, [("edu", "7")]),
            # 다른 주소의 경로 칸(빗금 바로 뒤)이 아니면 따로 적은 주소다: 공백·쉼표·가운뎃점·닫는 괄호 뒤.
            "example.org,www.asmedia.or.kr": site, "안성시청 www.anseong.go.kr/main 미디어센터 www.asmedia.or.kr": site,
            "누리집(www.anseong.go.kr/main·www.asmedia.or.kr)": site,
            "www.anseong.go.kr/ www.asmedia.or.kr": site, "www.anseong.go.kr/\nwww.asmedia.or.kr": site,
            "www.asmedia.or.kr/app/edu/view/7·www.asmedia.or.kr/app/edu/view/8": (True, [("edu", "7"), ("edu", "8")]),
            "시청(www.anseong.go.kr/main),미디어센터(www.asmedia.or.kr/app/edu/view/7)": (True, [("edu", "7")]),
            "www.asmedia.or.kr/notice/asmedia.or.kr/app/edu/view/9": site,
            # 강좌 주소는 호스트 바로 뒤 경로이고 종류는 한 칸 전체다. 붙여 쓴 두 주소도 각각 읽는다.
            "www.asmedia.or.kr/notice/app/edu/view/9": site,
            "WWW.ASMEDIA.OR.KR/app/media-art/view/658,asmedia.or.kr/app/edu/view/7?x=1":
                (True, [("edu", "7"), ("media-art", "658")]),
            # 스킴 있는 주소는 통째로 한 주소다. 그 호스트만 보고, 경로 속 이름·한글 경로 뒤 조각은 세지 않는다.
            "https://example.org/archive/asmedia.or.kr/app/edu/view/1": no,
            "https://example.org/a/(asmedia.or.kr/app/edu/view/4)": no,
            "https://example.org/안내/www.asmedia.or.kr/app/edu/view/1": no,
            "https://예시.asmedia.or.kr/app/edu/view/5 https://예시asmedia.or.kr/app/edu/view/6": no,
            "https://www.asmedia.or.kr@evil.example/app/edu/view/1": no,  # 호스트는 사용자 정보(…@) 뒤다.
            "https://user@www.asmedia.or.kr/app/edu/view/3": (True, [("edu", "3")]),
            "https://www.asmedia.or.kr에서 신청": site, "(HTTPS://WWW.ASMEDIA.OR.KR)": site,
            # 뒤에 도메인 칸이 이어지면(한글 칸 포함) 다른 호스트다. 번호 칸은 숫자뿐이어야 하고 조사는 붙어도 된다.
            "https://www.asmedia.or.kr.예시.kr/app/edu/view/7 www.asmedia.or.kr예시.com/app/edu/view/7": no,
            "www.asmedia.or.krx 안내 asmedia.or.kr-old": no,
            "https://www.asmedia.or.kr/app/edu/view/7abc?lang=ko www.asmedia.or.kr/app/edu/view/77abc": site,
            "https://www.asmedia.or.kr/app/edu/view/7.html www.asmedia.or.kr/app/edu/view/7.html": site,
            "https://www.asmedia.or.kr/app/edu/view/7+1.html www.asmedia.or.kr/app/edu/view/7@2x.png": site,
            "www.asmedia.or.kr/app/edu/view/7-1 www.asmedia.or.kr/app/edu/view/7_": site,
            "www.asmedia.or.kr/app/edu/view/7: 온라인 신청 (www.asmedia.or.kr/app/edu/view/8)":
                (True, [("edu", "7"), ("edu", "8")]),
            "https://www.asmedia.or.kr/app/edu/view/7에서 신청": (True, [("edu", "7")]),
            "www.asmedia.or.kr/app/edu/view/7. 신청": (True, [("edu", "7")]),
            "https://www.asmedia.or.kr:443/app/experience/view/2": (True, [("experience", "2")]),
            "센터(www.asmedia.or.kr) 신청:https://www.asmedia.or.kr/app/experience/view/8": (True, [("experience", "8")]),
            "[URL](https://www.asmedia.or.kr/app/experience/view/8)": (True, [("experience", "8")]),
            "https://example.org/go/https://www.asmedia.or.kr/app/edu/view/1": (True, [("edu", "1")]),  # 스킴이 다시 나오면 새 주소
            "https://www.asmedia.or.kr/app/edu/view/1,https://www.asmedia.or.kr/app/edu/view/2":
                (True, [("edu", "1"), ("edu", "2")]),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(attachments._asmedia_refs({"evidence": [{"text": text}], "n": 1}), expected)

    def test_linked_posts_are_checked_keyed_like_the_parser_reads_them_and_capped(self):
        base = "https://www.anseong.go.kr/portal/saeol/gosiView.do?mId=0501040000&notAncmtMgtNo="
        # 경로·인자는 같지만 받을 수 없는 원문(외부 호스트·포트·http)은 같은 글의 공식 주소를 막지 않는다.
        unusable = [GOSI_URL.replace("www.anseong.go.kr", host) for host in ("www.utic.go.kr", "www.anseong.go.kr:8443")]
        unusable.append(GOSI_URL.replace("https:", "http:"))
        raw = json.loads(document(*((url, f"v{n}") for n, url in enumerate(unusable, 1)), (CITY_URL, "v4")))
        # 역슬래시가 든 주소는 앞부분만 잘라 다른 글로 읽지 않고 통째로 버린다. ASCII 밖 글자(K 등)는 주소 끝으로 본다.
        library = "https://www.anseong.go.kr/library/bbs/view.do?bIdx="
        raw["data"]["notices"][1]["evidence"] = [
            f"{GOSI_URL}#top. {library}77\\88 {library}76#part\\88 {library}78\u212a"]
        raw["data"]["notices"][2]["evidence"] = [f"【{GOSI_URL.replace('https:', 'HTTPS:')}】"]  # 대문자 스킴, 붙은 괄호
        aliases = [f"https://www.anseong.go.kr/portal/saeol/gosiView.do?mId={n}&notAncmtMgtNo=75365" for n in range(8)]
        # 게시글 번호가 없거나 숫자가 아닌 주소는 게시글이 아니라 상한 자리를 쓰지 않는다.
        numberless = [f"https://www.anseong.go.kr/library/bbs/view.do?mId={n}" for n in range(8)]
        numberless.append("https://www.anseong.go.kr/library/bbs/view.do?bIdx=0x1&bIdx=77")
        raw["data"]["notices"][3]["evidence"] = [" ".join(numberless + aliases) + f" {base}75366 "
                                                 + CITY_URL.replace("mId=", "mId=9").replace("bIdx=", "x=1&bIdx=")]
        raw["data"]["notices"][0]["evidence"] = [
            f"{GOSI_URL} {base}75365 {base}1\ud800 {base}2&notAncmtMgtNo=3 {base}3&notAncmtMgtNo=2 {base}%32& "
            + " ".join(f"{base}{number}" for number in range(10, 20))]

        entries, over_limit = _sources(raw, [], linked=True)

        # 주소는 ASCII 글자까지만 읽어 뒤에 붙은 읽을 수 없는 글자가 robots 판정·요청에 닿지 않는다.
        # 같은 인자가 여러 번이면 파서처럼 첫 값으로 게시글을 가리고, 공지 하나는 게시글 8개까지만 끌어온다.
        linked = {event: [entry["official_url"] for entry in entries
                          if entry["origin"] == "linked" and entry["event_id"] == event] for event in ("e0", "e1", "e2", "e3")}
        self.assertEqual(linked["e0"], [GOSI_URL, f"{base}1", f"{base}2&notAncmtMgtNo=3", f"{base}3&notAncmtMgtNo=2",
                                        *(f"{base}{number}" for number in range(10, 14))])
        self.assertEqual(over_limit, 6)
        self.assertEqual((linked["e1"], linked["e2"]), ([GOSI_URL, f"{library}78"], [GOSI_URL]))
        # 게시글 번호가 같으면 다른 인자(mId 등)가 달라도 한 글이라 상한 자리를 하나만 쓰고, 자기 원문의 별칭도 뺀다.
        self.assertEqual(linked["e3"], [aliases[0], f"{base}75366"])
        self.assertEqual([entry["origin"] for entry in _sources(raw, ["https://www.anseong.go.kr/x.do"], linked=False)[0]],
                         ["public"] * 4 + ["extra"])

    def test_interrupted_run_resumes_only_unfinished_groups_with_the_fixed_list_and_pages(self):
        city2 = board_detail_url("city", "203044")
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG,
                       city2: city_notice("203044"), GOSI_URL: KeyboardInterrupt()})
        sources = ((CITY_URL, "v1"), (city2, "v2"), (GOSI_URL, "v3"))
        # 둘째 묶음까지 확정하고 셋째 묶음을 받다 강제로 멈춘다.
        with self.assertRaises(KeyboardInterrupt):
            self.run_collect(web, *sources)
        first = read_manifest(self.out)
        self.assertEqual({row["official_url"] for row in first}, {CITY_URL, city2})
        manifest = (self.root / "out" / "manifest.jsonl").read_bytes()
        pages = (self.root / "out" / "pages.jsonl").read_bytes()
        # 이어 받기: 목록은 고정본을 쓰고(새 목록 요청 없음), 확정된 묶음과 원문은 다시 요청하지 않는다.
        web.responses.update({CITY_URL: SourceHTTPError(503), city2: SourceHTTPError(503),
                              GOSI_URL: gosi_detail().encode()})
        web.calls.clear()
        collect(self.out, lambda: self.fail("고정한 목록을 다시 요청했습니다."), event_archive=self.archive, fetch=web,
                sleep=lambda _: None)
        rows = read_manifest(self.out)
        self.assertEqual([call for call in web.calls if call in (CITY_URL, city2, CITY_FILE)], [])
        self.assertEqual(rows[:len(first)], first)  # 확정된 줄은 그대로다.
        self.assertTrue((self.root / "out" / "manifest.jsonl").read_bytes().startswith(manifest))
        self.assertTrue((self.root / "out" / "pages.jsonl").read_bytes().startswith(pages))  # 원문 기록은 덧붙이기만
        self.assertEqual({row["official_url"] for row in rows[len(first):]}, {GOSI_URL})

    def test_half_finished_group_is_redone_with_the_first_page_bytes(self):
        city2 = board_detail_url("city", "203044")
        file2 = CITY_FILE.replace(ATTACH_ID, "f" * 64)
        page2 = city_notice("203044").replace(ATTACH_ID.encode(), b"f" * 64)
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG,
                       city2: page2, file2: KeyboardInterrupt()})
        with self.assertRaises(KeyboardInterrupt):  # 둘째 묶음의 원문은 받았고 첨부를 받다 멈춘다.
            self.run_collect(web, (CITY_URL, "v1"), (city2, "v2"))
        self.assertEqual({row["official_url"] for row in read_manifest(self.out)}, {CITY_URL})  # 반쪽 묶음은 없다.
        # 이어 받을 때 원문은 처음 받은 바이트를 쓰고(지금 주소가 다른 내용을 줘도), 그 묶음은 처음부터 다시 받는다.
        web.responses.update({city2: city_notice("203044"), file2: PNG})
        web.calls.clear()
        rows = self.run_collect(web, (CITY_URL, "v1"), (city2, "v2"))
        self.assertEqual(web.calls, [file2])
        self.assertEqual([(row["official_url"], row["status"], row.get("sha256")) for row in rows
                          if row["attachment_index"] == 2],
                         [(CITY_URL, "saved", hashlib.sha256(JPEG).hexdigest()),
                          (city2, "saved", hashlib.sha256(PNG).hexdigest())])

    def test_finished_old_or_differently_started_folders_are_refused_before_writing(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        self.run_collect(web, (CITY_URL, "v1"), extra=["https://www.anseong.go.kr/x.do"])
        folder = self.root / "out"

        def state(path):
            return {item.relative_to(path): item.read_bytes() if item.is_file() else None
                    for item in sorted(path.rglob("*"))}

        before = state(folder)
        for extra, message in ((["https://www.anseong.go.kr/x.do"], "이미 끝난"), ([], "다른 --extra-url")):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.run_collect(web, (CITY_URL, "v1"), extra=extra)
        with self.assertRaisesRegex(ValueError, "새 폴더"):
            complete(self.new_out("empty"), browser_factory=lambda root: FakeBrowser({}), fetch=web)
        # 옛 형식(snapshot.json 없이 manifest가 있는) 폴더는 collect·complete 모두 쓰지 않고 멈춘다.
        old = self.new_out("old")
        write_manifest(old, [{"event_id": "e0", "document_version_id": "v1", "official_url": CITY_URL,
                              "attachment_index": 1, "status": "skipped_robots", "source_url": CITY_IMAGE,
                              "stale": True}])
        old_before = state(self.root / "old")
        with self.assertRaisesRegex(ValueError, "옛 형식"):
            self.run_collect(web, (CITY_URL, "v1"), out=old)
        with self.assertRaisesRegex(ValueError, "새 폴더"):
            complete(old, browser_factory=lambda root: FakeBrowser({}), fetch=web)
        self.assertEqual((state(folder), state(self.root / "old")), (before, old_before))

    def test_a_new_folder_does_not_inherit_an_earlier_success(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        first = self.run_collect(web, (CITY_URL, "v1"))
        web.responses[CITY_FILE] = SourceHTTPError(503)
        second = self.run_collect(web, (CITY_URL, "v1"), out=self.new_out("again"))
        self.assertEqual([(row["status"], row["sha256"]) for row in second if row["attachment_index"] == 2],
                         [("failed", None)])
        self.assertEqual(read_manifest(self.out), first)  # 이전 폴더는 그대로다.

    def test_exhausted_failure_is_not_requested_again_and_keeps_its_reason(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(),
                       CITY_FILE: SourceHTTPError(503)})
        rows = self.run_collect(web, (CITY_URL, "v1"))
        rows[1]["attempts"] = attachments.MAX_ATTEMPTS
        write_manifest(self.out, rows)
        browser = FakeBrowser({CITY_IMAGE: {"raw": PNG, "final_url": CITY_IMAGE}})
        web.calls.clear()
        complete(self.out, browser_factory=lambda root: browser, fetch=web, sleep=lambda _: None)
        row = read_manifest(self.out)[1]
        self.assertEqual((web.calls, [call[1] for call in browser.calls]), ([], [CITY_IMAGE]))
        self.assertEqual((row["status"], row["reason"], row["retryable"], row["attempts"]),
                         ("failed", "HTTP 503", True, attachments.MAX_ATTEMPTS))

    def test_broad_item_error_keeps_a_method_so_complete_retries_it(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(),
                       CITY_FILE: RuntimeError("저장 중 오류")})
        rows = self.run_collect(web, (CITY_URL, "v1"))
        self.assertEqual((rows[1]["status"], rows[1]["fetch_method"], rows[1]["retryable"]), ("failed", "http", True))
        self.assertEqual(_plan(rows[1]), ("http", SMALL))

    def test_unreadable_robots_stops_and_crawl_delay_sets_interval(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ValueError(
            "www.anseong.go.kr 응답의 인코딩을 지원하지 않습니다.")})
        with self.assertRaisesRegex(ValueError, "멈춥니다"):
            self.run_collect(web, (CITY_URL, "v1"))
        self.assertTrue(web.calls and all(call.endswith("/robots.txt") for call in web.calls))
        sleeps: list[float] = []
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": b"User-agent: *\nCrawl-delay: 5\n",
                       CITY_URL: city_notice(), CITY_FILE: JPEG, CITY_IMAGE: PNG})
        self.run_collect(web, (CITY_URL, "v1"), sleep=sleeps.append)
        self.assertEqual(sleeps.count(5.0), 3)  # 원문·첨부·이미지 요청 모두 5초 간격

    def test_page_blocked_by_robots_is_not_requested(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": b"User-agent: *\nDisallow: /portal/\n"})
        rows = self.run_collect(web, (CITY_URL, "v1"))
        self.assertEqual(rows[0]["status"], "page_skipped_robots")
        self.assertNotIn(CITY_URL, web.calls)

    def test_error_bodies_are_failed_and_unverified_text_is_marked(self):
        web = FakeWeb({CITY_URL: city_notice(), CITY_FILE: b"<script>alert('login');</script>"})
        rows = self.run_collect(web, (CITY_URL, "v1"))
        self.assertEqual((rows[1]["status"], rows[1]["format_by_header"]), ("failed", "html"))
        web.responses[CITY_FILE] = b"plain text file"
        rows = self.run_collect(web, (CITY_URL, "v1"), out=self.new_out("text"))
        self.assertEqual((rows[1]["status"], rows[1]["format_by_header"]), ("saved_unverified", "text"))

    def test_other_event_deleted_gosi_and_generic_pages_are_not_zero_attachments(self):
        road = "https://www.anseong.go.kr/depart/roadConstruction/view.do?idx=1&mId=0901020300&state=2"
        web = FakeWeb({EVENT_DETAIL: json.dumps({"idx": 999, "title": "다른 행사", "attachId": "c" * 64}).encode(),
                       GOSI_URL: gosi_detail(title="", files=()).encode(), road: b"<p>map</p>"})
        rows = self.run_collect(web, (EVENT_DETAIL, "v1"), (GOSI_URL, "v2"), (road, "v3"))
        self.assertEqual([row["status"] for row in rows], ["parse_failed", "parse_failed", "no_candidates"])

    def test_invalid_welfare_address_is_recorded_without_stopping(self):
        welfare = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        archive = self.root.parent.parent / "welfare"
        archive.mkdir()
        (archive / "detail-WLF00000915.xml").write_bytes(detail_xml("WLF00000915", (
            "<basfrmList><wlfareInfoDtlCd>040</wlfareInfoDtlCd><wlfareInfoReldNm>a.hwp</wlfareInfoReldNm>"
            "<wlfareInfoReldCn>https://[www.bokjiro.go.kr/x</wlfareInfoReldCn></basfrmList>")))
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        collect(self.out, lambda: document((welfare, "v1"), (CITY_URL, "v2")), event_archive=self.archive,
                welfare_archive=archive, fetch=web, sleep=lambda _: None)
        rows = read_manifest(self.out)
        self.assertEqual([row["status"] for row in rows], ["failed", "skipped_robots", "saved"])

    def test_media_center_poster_is_fetched_even_after_another_source_skipped_it(self):
        # 복지 서식이 같은 센터 주소를 먼저 가리켜 건너뛰어도(허용 밖) 고른 강좌의 포스터 줄은 따로 받는다.
        welfare = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        archive = self.root.parent.parent / "welfare"
        archive.mkdir()
        (archive / "detail-WLF00000915.xml").write_bytes(detail_xml("WLF00000915", (
            "<basfrmList><wlfareInfoDtlCd>040</wlfareInfoDtlCd><wlfareInfoReldNm>a.png</wlfareInfoReldNm>"
            f"<wlfareInfoReldCn>{POSTER}</wlfareInfoReldCn></basfrmList>")))
        raw = json.loads(document((welfare, "v1"), (CITY_URL, "v2")))
        raw["data"]["notices"][1].update(title="가족 더빙", application_method={"value": "www.asmedia.or.kr"},
                                         occurrences={"knowledge": "known", "value": ["2026-12-12"]})
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG,
                       attachments.ASMEDIA_CATALOG_URL: catalog(course("가족 더빙")), POSTER: PNG})
        result = collect(self.out, lambda: json.dumps(raw).encode(), event_archive=self.archive,
                         welfare_archive=archive, fetch=web, sleep=lambda _: None)
        rows = read_manifest(self.out)
        self.assertEqual([(row["origin"], row["status"]) for row in rows if row.get("source_url") == POSTER],
                         [("public", "skipped_host"), ("asmedia", "saved")])
        # 실행 결과의 요청 주소 수는 전처럼 건너뛴 후보까지 포함한 고유 주소 수다.
        self.assertEqual(result["requested_attachment_urls"], len({row["source_url"] for row in rows if row.get("source_url")}))
        # 포스터를 받지 못했으면 보고서는 그 줄을 센터 호스트로 센다(복지 줄이 가리킨 같은 주소는 종전대로 기타 호스트).
        failed = [{**row, "status": "failed"} if row["origin"] == "asmedia" else row for row in rows]
        self.assertIn("image:failed:http:없음:www.asmedia.or.kr", attachments.summarize(failed)["unresolved_by_class"])

    def test_page_saved_before_its_index_entry_is_used_on_resume(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        real = attachments._write_jsonl

        def stop_before_index(out, name, rows):
            if name == "pages.jsonl":
                raise KeyboardInterrupt  # 원문 바이트는 pages/에 있고 색인은 아직 쓰지 않았다.
            real(out, name, rows)

        with patch.object(attachments, "_write_jsonl", side_effect=stop_before_index), \
                self.assertRaises(KeyboardInterrupt):
            self.run_collect(web, (CITY_URL, "v1"))
        # 이어 받기: 지금 주소가 다른 원문(다른 첨부)을 줘도 그 주소의 처음 바이트를 쓰고 색인을 되살린다.
        web.responses[CITY_URL] = city_notice().replace(ATTACH_ID.encode(), b"f" * 64)
        web.calls.clear()
        rows = self.run_collect(web, (CITY_URL, "v1"))
        self.assertNotIn(CITY_URL, web.calls)
        self.assertEqual([row["source_url"] for row in rows], [CITY_IMAGE, CITY_FILE])
        self.assertEqual([(record["official_url"], record["status"], record["sha256"])
                          for record in attachments._read_jsonl(self.out, "pages.jsonl")],
                         [(CITY_URL, "fetched", hashlib.sha256(city_notice()).hexdigest())])

    def test_pages_are_named_by_address_so_equal_content_hashes_never_share_a_file(self):
        city2 = board_detail_url("city", "203044")
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(),
                       city2: city_notice("203044"), CITY_FILE: JPEG})
        real = hashlib.sha256

        def same_for_pages(data=b"", *args, **kwargs):  # 두 원문의 내용 해시가 같다고 가정한다(주소는 실제 해시).
            return real(b"same" if bytes(data).startswith(b"<form") else data, *args, **kwargs)

        with patch.object(attachments.hashlib, "sha256", side_effect=same_for_pages):
            self.run_collect(web, (CITY_URL, "v1"), (city2, "v2"))
            records = attachments._read_jsonl(self.out, "pages.jsonl")
            self.assertEqual(len({record["file"] for record in records}), 2)
            self.assertEqual([attachments._fixed_page(self.out, record)["raw"] for record in records],
                             [city_notice(), city_notice("203044")])

    def test_archive_content_and_absolute_path_are_fixed_at_the_first_run(self):
        (self.archive / "page-2.json").write_bytes(event_page({"IDX": 8, "TITLE": "다른 행사", "ATTACH_ID": None}))
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: KeyboardInterrupt()})
        with self.assertRaises(KeyboardInterrupt):
            self.run_collect(web, (EVENT_API_URL, "v1"), (CITY_URL, "v2"))
        snapshot = json.loads((self.root / "out" / "snapshot.json").read_bytes())
        self.assertEqual(snapshot["event_archive"], str(self.archive))
        folder = self.root / "out"
        before = {path: path.read_bytes() if path.is_file() else None for path in folder.rglob("*")}
        web.responses[CITY_URL] = city_notice()
        # 제목 대조에 쓰는 다른 보관 쪽이 바뀌면 쓰기 전에 멈춘다.
        (self.archive / "page-2.json").write_bytes(event_page({"IDX": 8, "TITLE": "합성 행사", "ATTACH_ID": "X"}))
        with self.assertRaisesRegex(ValueError, "보관 묶음"):
            self.run_collect(web, (EVENT_API_URL, "v1"), (CITY_URL, "v2"))
        (self.archive / "page-2.json").write_bytes(event_page({"IDX": 8, "TITLE": "다른 행사", "ATTACH_ID": None}))
        # 같은 내용이라도 다른 곳을 가리키는 상대 경로는 받지 않는다(절대 경로로 고정해 대조).
        elsewhere = self.root.parent.parent / "elsewhere"
        shutil.copytree(self.archive, elsewhere / self.archive.name)
        with contextlib.chdir(elsewhere), self.assertRaisesRegex(ValueError, "보관 묶음"):
            collect(self.out, lambda: self.fail("목록을 다시 요청했습니다."), event_archive=Path(self.archive.name),
                    fetch=web, sleep=lambda _: None)
        self.assertEqual({path: path.read_bytes() if path.is_file() else None for path in folder.rglob("*")}, before)
        with contextlib.chdir(self.archive.parent):  # 같은 곳이면 상대 경로로도 이어 받는다.
            collect(self.out, lambda: self.fail("목록을 다시 요청했습니다."), event_archive=Path(self.archive.name),
                    fetch=web, sleep=lambda _: None)
        self.assertEqual({row["official_url"] for row in read_manifest(self.out)}, {EVENT_API_URL, CITY_URL})

    def test_first_run_without_notices_ends_with_an_empty_manifest(self):
        self.assertEqual(self.run_collect(FakeWeb({})), [])
        self.assertEqual((self.root / "out" / "manifest.jsonl").read_bytes(), b"")
        self.assertFalse((self.root / "out" / "collect.json").exists())  # 실행 요약은 표준 출력으로만 낸다.
        with self.assertRaisesRegex(ValueError, "이미 끝난"):
            self.run_collect(FakeWeb({}))

    def test_unreadable_source_address_is_a_page_failure_and_the_run_continues(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        rows = self.run_collect(web, ("https://[", "v1"), (CITY_URL, "v2"))
        self.assertEqual([(row["official_url"], row["status"]) for row in rows],
                         [("https://[", "page_failed"), (CITY_URL, "skipped_robots"), (CITY_URL, "saved")])
        self.assertIn("해석할 수 없습니다", rows[0]["reason"])

    def test_archived_sources_are_read_only_up_to_the_limit(self):
        welfare = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        archive = self.root.parent.parent / "welfare"
        archive.mkdir()
        (archive / "detail-WLF00000915.xml").write_bytes(detail_xml("WLF00000915", "<basfrmList/>" * 500))
        with patch.object(attachments, "MAX_BYTES", 4096):
            collect(self.out, lambda: document((welfare, "v1")), event_archive=self.archive, welfare_archive=archive,
                    fetch=FakeWeb({}), sleep=lambda _: None)
            row = read_manifest(self.out)[0]
            self.assertEqual((row["status"], row["reason"]), ("page_failed", "보관 원본이 허용 크기를 초과했습니다."))
            # 행사 보관 쪽은 제목 대조에 모두 쓰이므로 상한을 넘는 쪽이 있으면 쓰기 전에 멈춘다.
            (self.archive / "page-2.json").write_bytes(event_page({"IDX": 9, "TITLE": "가" * 4096}))
            fresh = self.new_out("fresh")
            with self.assertRaisesRegex(ValueError, "허용 크기를 초과"):
                collect(fresh, lambda: document((CITY_URL, "v1")), event_archive=self.archive, fetch=FakeWeb({}),
                        sleep=lambda _: None)
        self.assertEqual(list((self.root / "fresh").iterdir()), [])

    def test_archive_total_size_is_bounded_before_anything_is_written(self):
        # 보관 묶음은 한 번 읽어 메모리에 두므로 파일별 상한과 별도로 묶음 총량에도 한도를 둔다.
        welfare = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        archive = self.root.parent.parent / "welfare"
        archive.mkdir()
        for number in range(3):
            (archive / f"detail-WLF0000091{number}.xml").write_bytes(detail_xml(f"WLF0000091{number}", "<basfrmList/>" * 50))
        size = sum(path.stat().st_size for path in archive.iterdir())
        with patch.object(attachments, "ARCHIVE_TOTAL_BYTES", size - 1):
            with self.assertRaisesRegex(ValueError, "허용 총량을 초과"):
                collect(self.out, lambda: document((welfare, "v1")), event_archive=self.archive, welfare_archive=archive,
                        fetch=FakeWeb({}), sleep=lambda _: None)
        self.assertEqual(list((self.root / "out").iterdir()), [])
        with patch.object(attachments, "ARCHIVE_TOTAL_BYTES", size):
            collect(self.out, lambda: document((welfare, "v1")), event_archive=self.archive, welfare_archive=archive,
                    fetch=FakeWeb({}), sleep=lambda _: None)
        self.assertEqual(len(read_manifest(self.out)), 1)

    def test_archive_bytes_are_read_once_for_title_matching_and_the_snapshot_hash(self):
        # 원문 쪽(page-1)에는 제목이 없고 다른 쪽(page-2)에서 제목으로 첨부를 찾는다.
        (self.archive / "page-1.json").write_bytes(event_page({"IDX": 1, "TITLE": "관계없는 행사", "ATTACH_ID": None}))
        (self.archive / "page-2.json").write_bytes(event_page(
            {"IDX": 7, "TITLE": "합성 행사", "ATTACH_ID": "FILE_1", "THUMBNAIL": THUMBNAIL}))
        thumbnail_b = THUMBNAIL.replace("FILE_1", "FILE_2")
        real = attachments._bounded

        def swap_after_reading(path):  # 제목 판독 직후 page-2를 A에서 B로 바꾼다.
            raw = real(path)
            if path.name == "page-2.json" and b"FILE_2" not in path.read_bytes():
                path.write_bytes(event_page({"IDX": 7, "TITLE": "합성 행사", "ATTACH_ID": "FILE_2",
                                             "THUMBNAIL": thumbnail_b}))
            return raw

        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, THUMBNAIL: JPEG, thumbnail_b: PNG,
                       CITY_URL: KeyboardInterrupt()})
        sources = ((EVENT_API_URL, "v1"), (CITY_URL, "v2"), (EVENT_API_URL, "v3"))
        with patch.object(attachments, "_bounded", side_effect=swap_after_reading), \
                self.assertRaises(KeyboardInterrupt):
            self.run_collect(web, *sources)
        self.assertEqual([row["source_url"] for row in read_manifest(self.out)], [THUMBNAIL])  # A로 확정
        # 스냅숏은 판독에 쓴 바이트(A)의 해시를 고정하므로, 지금 B인 보관 묶음으로는 이어 받지 않는다.
        web.responses[CITY_URL] = city_notice()
        with self.assertRaisesRegex(ValueError, "보관 묶음"):
            self.run_collect(web, *sources)
        self.assertNotIn(thumbnail_b, web.calls)

    def test_interrupted_empty_first_run_is_finished_with_an_empty_manifest_on_resume(self):
        with patch.object(attachments, "write_manifest", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.run_collect(FakeWeb({}))
        self.assertFalse((self.root / "out" / "manifest.jsonl").exists())
        self.assertEqual(self.run_collect(FakeWeb({})), [])  # 이어 받으면 고정한 목록으로 0줄을 확정한다.
        self.assertEqual((self.root / "out" / "manifest.jsonl").read_bytes(), b"")
        with self.assertRaisesRegex(ValueError, "이미 끝난"):
            self.run_collect(FakeWeb({}))

    def test_event_page_number_outside_ascii_digits_is_that_source_page_failure(self):
        superscript = EVENT_API_URL.replace("currentPage=1", "currentPage=%C2%B2")  # `²`는 isdigit()을 통과한다.
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        rows = self.run_collect(web, (superscript, "v1"), (CITY_URL, "v2"))
        self.assertEqual([(row["official_url"], row["status"]) for row in rows],
                         [(superscript, "page_failed"), (CITY_URL, "skipped_robots"), (CITY_URL, "saved")])
        self.assertIn("쪽 번호", rows[0]["reason"])

    def test_welfare_archive_files_are_read_only_up_to_the_limit_from_the_first_run(self):
        welfare = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        archive = self.root.parent.parent / "welfare"
        archive.mkdir()
        (archive / "detail-WLF00000915.xml").write_bytes(b"<" + b"x" * 16383)  # 16,384바이트
        reads: Counter = Counter()
        real_open = Path.open

        class Counted:
            def __init__(self, stream, name):
                self.stream, self.name = stream, name

            def read(self, size=-1):
                data = self.stream.read(size)
                reads[self.name] += len(data)
                return data

            def readinto(self, buffer):
                size = self.stream.readinto(buffer)
                reads[self.name] += size or 0
                return size

            def readable(self):
                return True

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.stream.close()

        def counting_open(path, mode="r", *args, **kwargs):
            stream = real_open(path, mode, *args, **kwargs)
            return Counted(stream, path.name) if path.name.startswith("detail-") else stream

        with patch.object(attachments, "MAX_BYTES", 4096), patch.object(Path, "open", counting_open):
            collect(self.out, lambda: document((welfare, "v1")), event_archive=self.archive, welfare_archive=archive,
                    fetch=FakeWeb({}), sleep=lambda _: None)
        self.assertLessEqual(reads["detail-WLF00000915.xml"], 4097)  # 해시 계산도 상한+1바이트까지만 읽는다.
        row = read_manifest(self.out)[0]
        self.assertEqual((row["status"], row["reason"]), ("page_failed", "보관 원본이 허용 크기를 초과했습니다."))

    def test_unsuccessful_event_archive_page_stops_before_writing(self):
        (self.archive / "page-2.json").write_bytes(b'{"success":false}')
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, THUMBNAIL: JPEG})
        with self.assertRaisesRegex(ValueError, "page-2.json"):
            self.run_collect(web, (EVENT_API_URL, "v1"))
        self.assertEqual(list((self.root / "out").iterdir()), [])
        self.assertEqual(web.calls, [])

    def test_external_host_named_like_a_board_kind_is_not_linked_to_the_event_archive(self):
        unrelated = "https://event-api/unrelated?currentPage=1"
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, THUMBNAIL: JPEG})
        rows = self.run_collect(web, (unrelated, "v1"))
        self.assertEqual([(row["page_status"], row["status"], row["board"]) for row in rows],
                         [("page_skipped_host", "page_skipped_host", "기타 호스트")])
        self.assertNotIn(THUMBNAIL, web.calls)

    def test_snapshot_of_the_previous_format_is_refused_with_its_own_reason(self):
        self.out.write(None, "notices.json", document((CITY_URL, "v1")))
        self.out.write(None, "snapshot.json", json.dumps({  # 해시 키가 없는 이전 형식(develop 0063e69)
            "extra_urls": [], "event_archive": str(self.archive), "welfare_archive": None,
            "created_at": "2026-12-05T00:00:00Z"}).encode())
        before = sorted(path.name for path in (self.root / "out").iterdir())
        with self.assertRaisesRegex(ValueError, "이전 형식의 스냅숏"):
            self.run_collect(FakeWeb({}), (CITY_URL, "v1"))
        self.assertEqual(sorted(path.name for path in (self.root / "out").iterdir()), before)

    def test_recovered_archived_page_record_keeps_its_archive_path(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, THUMBNAIL: JPEG})
        real = attachments._write_jsonl

        def stop_before_index(out, name, rows):
            if name == "pages.jsonl":
                raise KeyboardInterrupt
            real(out, name, rows)

        with patch.object(attachments, "_write_jsonl", side_effect=stop_before_index), \
                self.assertRaises(KeyboardInterrupt):
            self.run_collect(web, (EVENT_API_URL, "v1"))
        self.run_collect(web, (EVENT_API_URL, "v1"))
        [record] = attachments._read_jsonl(self.out, "pages.jsonl")
        self.assertEqual((record["status"], record["archive"]), ("archived", str(self.archive / "page-1.json")))

    def test_json_error_bodies_stay_failed_for_browser_supplement(self):
        long_integer = b'{"errorCode":' + b"1" * 4301 + b"}"  # 4,315바이트(정수 변환 한도를 넘는 정수)
        large = b'{"error":"' + b"x" * (1024 * 1024 + 1 - 12) + b'"}'  # 1,048,577바이트(검사 한도를 넘음)
        self.assertEqual((len(long_integer), len(large)), (4315, 1024 * 1024 + 1))
        for body in (long_integer, large):
            with self.subTest(size=len(body)):
                web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(),
                               CITY_FILE: (body, {"content-type": "application/json"})})
                row = self.run_collect(web, (CITY_URL, "v1"), out=self.new_out(f"json-{len(body)}"))[1]
                self.assertEqual((row["status"], row["file"]), ("failed", None))  # 저장 완료로 두지 않는다.
                self.assertTrue(row["reason"])
                self.assertEqual(_plan(row), ("browser", SMALL))  # complete가 브라우저로 보완한다.

    def test_event_source_on_another_port_is_not_linked_to_the_archive(self):
        ported = EVENT_API_URL.replace("www.anseong.go.kr", "www.anseong.go.kr:8443")
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, THUMBNAIL: JPEG})
        rows = self.run_collect(web, (ported, "v1"))
        self.assertNotEqual(rows[0]["page_status"], "archived")
        self.assertEqual([row["status"] for row in rows], ["page_failed"])
        self.assertNotIn(THUMBNAIL, web.calls)

    def test_gosi_without_preview_links_is_parse_failed_and_nothing_is_requested(self):
        files = (("다른공고.pdf", "other_1.pdf", "/up"),)
        links = "".join(f"<p><a href=\"javascript:goDownload('{user}', '{system}', '{path}')\">{user}</a></p>"
                        for user, system, path in files)
        web = FakeWeb({GOSI_URL: gosi_detail(title="다른 고시", files=files, links=links).encode()})
        rows = self.run_collect(web, (GOSI_URL, "v1"))
        self.assertEqual([(row["status"], row["attachment_index"]) for row in rows], [("parse_failed", None)])
        self.assertEqual([call for call in web.calls if "FileDown" in call], [])
        self.assertIn("바로 보기", rows[0]["reason"])
        # 첨부가 하나도 없는(제목 있는) 다른 고시의 상세도 번호를 확인할 근거가 없어 '첨부 없음'이 아니다.
        rows = self.run_collect(FakeWeb({GOSI_URL: gosi_detail("75366", files=()).encode()}), (GOSI_URL, "v1"),
                                out=self.new_out("empty-gosi"))
        self.assertEqual([row["status"] for row in rows], ["parse_failed"])

    def test_failed_robots_lookup_is_recorded_for_the_later_steps(self):
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": SourceHTTPError(404), CITY_URL: city_notice(),
                       CITY_FILE: JPEG})
        rows = self.run_collect(web, (CITY_URL, "v1"))
        self.assertEqual([row["robots"] for row in rows], ["unavailable", "unavailable"])
        # 빈 기록이 남아, 같은 폴더를 다시 여는 단계(이어 받기·complete)도 받지 못한 조회로 본다.
        self.assertEqual((self.root / "out" / "robots" / "www.anseong.go.kr.txt").read_bytes(), b"")
        self.assertIsNone(attachments._saved_robots(self.out, "www.anseong.go.kr"))


class OutputDirTest(unittest.TestCase):
    def test_output_must_sit_directly_under_the_main_private_root(self):
        with TemporaryDirectory() as temporary:
            root = private_root(temporary)
            for out in (Path(temporary).resolve() / "elsewhere", root / "a" / "b", Path(temporary).resolve() / "x"):
                with self.subTest(out=out), self.assertRaises(ValueError):
                    OutputDir(out, root)
            # 이름이 data/private여도 본 저장소의 것이 아니면 받지 않는다(worktree 쪽 data/private 포함).
            other = Path(temporary).resolve() / "worktree" / "data" / "private"
            other.mkdir(parents=True, mode=0o700)
            with self.assertRaisesRegex(ValueError, "본 작업 트리"):
                OutputDir(other / "out", root)
            (root / "out").mkdir(mode=0o700)
            os.symlink(Path(temporary).resolve(), root / "out" / "files")
            with OutputDir(root / "out", root) as out, self.assertRaises(ValueError):
                out.write("files", "x.png", PNG)  # 하위 폴더는 처음 쓸 때 열고, 심볼릭 링크면 거부한다.
            self.assertFalse((Path(temporary).resolve() / "x.png").exists())
            os.unlink(root / "out" / "files")
            # 확인 중에 루트가 바뀌면(열어 둔 fd와 경로의 대상이 다르면) 받지 않는다.
            with patch.object(attachments.os.path, "samestat", return_value=False), \
                    self.assertRaisesRegex(ValueError, "바뀌었거나"):
                OutputDir(root / "out", root)

    def test_main_private_root_is_the_single_main_checkout_one(self):
        result = subprocess.CompletedProcess([], 0, stdout="/repo/main/.git\n")
        with patch.object(attachments.subprocess, "run", return_value=result) as run:
            self.assertEqual(main_private_root(), Path("/repo/main/data/private"))
        self.assertIn("--git-common-dir", run.call_args.args[0])
        with patch.object(attachments.subprocess, "run", side_effect=OSError("git 없음")), \
                self.assertRaisesRegex(ValueError, "Git 저장소"):
            OutputDir(Path("/repo/main/data/private/out"))
        # 실제 저장소에서도 한 경로이고, 그것은 Git 공용 디렉터리의 부모 아래다.
        common = subprocess.run(["git", "-C", str(Path(__file__).parent), "rev-parse", "--path-format=absolute",
                                 "--git-common-dir"], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(main_private_root(), Path(common).parent / "data" / "private")

    def test_store_repairs_partial_larger_or_linked_files_and_keeps_identical_one(self):
        root, out = output(self)
        files = root / "out" / "files"
        files.mkdir(mode=0o700)
        name = hashlib.sha256(PNG).hexdigest() + ".png"
        for broken in (PNG[:3], PNG + b"extra bytes", None):  # 중단된 쓰기·더 큰 파일·심볼릭 링크
            target = files / name
            if target.exists() or target.is_symlink():
                target.unlink()
            if broken is None:
                os.symlink(root.parent / "elsewhere", target)
            else:
                target.write_bytes(broken)
            out.store(name, PNG)
            self.assertEqual((target.is_symlink(), target.read_bytes()), (False, PNG))
        before = os.stat(files / name).st_ino
        out.store(name, PNG)
        self.assertEqual(os.stat(files / name).st_ino, before)
        self.assertEqual(oct(os.stat(files / name).st_mode & 0o777), "0o600")

    def test_a_second_run_on_the_same_folder_is_refused_without_a_lock_file(self):
        root, first = output(self)
        with self.assertRaisesRegex(ValueError, "다른 실행"):
            OutputDir(root / "out", root)
        self.assertEqual(sorted(path.name for path in (root / "out").iterdir()), [])  # 하위 폴더도 쓸 때 만든다.
        first.close()  # 잠금은 fd와 함께 풀린다(프로세스가 끝나도 마찬가지).
        OutputDir(root / "out", root).close()

    def test_report_opens_read_only_and_creates_nothing(self):
        with TemporaryDirectory() as temporary:
            root = private_root(temporary)
            with self.assertRaises(ValueError):  # 없는 폴더를 만들지 않는다.
                OutputDir(root / "missing", root, write=False)
            with self.assertRaises(ValueError):  # complete도 없는 폴더를 만들지 않는다.
                OutputDir(root / "missing", root, create=False)
            self.assertFalse((root / "missing").exists())
            (root / "old").mkdir(mode=0o700)
            (root / "old" / "manifest.jsonl").write_text("", encoding="utf-8")
            with OutputDir(root / "old", root, write=False) as out:
                self.assertEqual(read_manifest(out), [])
                with OutputDir(root / "old", root):  # 읽기 전용은 잠그지 않는다.
                    pass
            self.assertEqual(sorted(path.name for path in (root / "old").iterdir()), ["manifest.jsonl"])

    def test_same_hash_name_with_other_bytes_keeps_the_existing_file_and_fails_the_row(self):
        root, out = output(self)
        files = root / "out" / "files"
        files.mkdir(mode=0o700)
        name = hashlib.sha256(PNG).hexdigest() + ".png"
        (files / name).write_bytes(JPEG)
        # 내용 해시가 이름과 맞는 정상 파일인데 바이트가 다르면(해시 충돌) 덮어쓰지 않는다.
        with patch.object(attachments, "_file_digest", return_value=hashlib.sha256(PNG).hexdigest()):
            self.assertFalse(out.store(name, PNG))
            result = attachments._store(out, PNG, attachments._result("http", SMALL))
        self.assertEqual((files / name).read_bytes(), JPEG)
        self.assertEqual((result["status"], result["file"]), ("failed", None))
        self.assertIn("기존 파일 보존", result["reason"])
        # 대조할 수 없는 대상(일반 파일이 아님)도 그대로 둔다.
        other = hashlib.sha256(JPEG).hexdigest() + ".jpeg"
        (files / other).mkdir()
        self.assertFalse(out.store(other, JPEG))
        self.assertTrue((files / other).is_dir())

    def test_manifest_with_unicode_line_separator_round_trips(self):
        _, out = output(self)
        rows = [{"official_url": "u", "status": "saved", "title": "줄 구분 문단"}]
        write_manifest(out, rows)
        self.assertEqual(read_manifest(out), rows)


class CompleteTest(unittest.TestCase):
    def setUp(self):
        self.root, self.out = output(self)
        self.out.write(None, "snapshot.json", b"{}")  # collect가 만든 스냅숏 폴더
        self.out.write("robots", "www.anseong.go.kr.txt", ROBOTS)
        self.base = {"event_id": "e", "official_url": CITY_URL, "board": "city", "source_title": "합성 공지",
                     "notice_title": "합성 공지", "document_version_id": "v", "page_status": "fetched"}

    def test_folder_started_by_rules_this_version_does_not_know_is_left_alone(self):
        self.out.write(None, "snapshot.json", b'{"entry_rules": 4}')
        large = {**self.base, "attachment_index": 0, "status": "too_large", "fetch_method": "http", "kind": "attachment",
                 "source_url": "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=c&fileSn=d"}
        web = FakeWeb({large["source_url"]: PNG})
        write_manifest(self.out, [large])
        manifest = (self.root / "out" / "manifest.jsonl").read_bytes()
        with self.assertRaisesRegex(ValueError, "모르는 묶음 규칙"):
            complete(self.out, browser_factory=lambda root: None, fetch=web, sleep=lambda _: None)
        self.assertEqual(((self.root / "out" / "manifest.jsonl").read_bytes(), web.calls), (manifest, []))

    def run_complete(self, rows, browser, web=None):
        write_manifest(self.out, rows)
        roots = []
        result = complete(self.out, browser_factory=lambda root: roots.append(root) or browser,
                          fetch=web or FakeWeb({}), sleep=lambda _: None)
        self.roots = roots
        return read_manifest(self.out), result

    def test_supplements_blocked_refused_and_large_files(self):
        image = "https://www.anseong.go.kr/common/imgView.do?attachId=a&fileSn=b&mode=origin"
        refused = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=r&fileSn=s"
        large = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=c&fileSn=d"
        allowed_image = "https://www.anseong.go.kr/edu/common/imgView.do?attachId=e&fileSn=f"
        big_http = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=g&fileSn=h"
        rows = [
            {**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": image,
             "status": "skipped_robots"},
            {**self.base, "attachment_index": 2, "kind": "attachment", "label": "a.hwp", "source_url": refused,
             "status": "failed", "reason": "HTTP 403", "format_by_header": None},  # fetch_method 없는 이전 기록
            {**self.base, "attachment_index": 3, "kind": "attachment", "label": "큰.pdf", "source_url": large,
             "status": "failed", "reason": None, "fetch_method": "http", "format_by_header": "html"},
            {**self.base, "attachment_index": 4, "kind": "image", "label": None, "source_url": allowed_image,
             "status": "skipped_image"},
            {**self.base, "attachment_index": 5, "kind": "attachment", "label": "없음.pdf", "source_url": large,
             "status": "failed", "reason": "HTTP 404", "fetch_method": "http", "format_by_header": None},
            {**self.base, "attachment_index": 6, "kind": "attachment", "label": "스크립트.hwpx", "source_url": None,
             "status": "no_url"},
            {**self.base, "attachment_index": None, "status": "no_attachments"},
            {**self.base, "attachment_index": 7, "kind": "attachment", "label": "스캔.pdf", "source_url": big_http,
             "status": "too_large", "reason": "응답이 허용 크기를 초과했습니다.", "format_by_header": None},
        ]
        browser = FakeBrowser({
            image: {"raw": PNG, "final_url": image},
            refused: {"raw": ole("FileHeader"), "disposition": 'attachment; filename="a.hwp"', "final_url": refused},
            large: [ValueError("브라우저 응답이 허용 크기를 초과했습니다."), {"raw": b"%PDF-1.7 big", "final_url": large}],
        })
        web = FakeWeb({allowed_image: JPEG, big_http: b"%PDF-1.7 scanned"})
        updated, result = self.run_complete(rows, browser, web)

        self.assertEqual([(row["status"], row.get("fetch_method"), row.get("robots"), row.get("size_limit"))
                          for row in updated], [
            ("saved", "browser", "disallowed", SMALL), ("saved", "browser", "allowed", SMALL),
            ("saved", "browser", "allowed", LARGE), ("saved", "http", "allowed", SMALL),
            ("failed", "http", "allowed", None), ("no_url", None, None, None),
            ("no_attachments", None, None, None), ("saved", "http", "allowed", LARGE)])
        self.assertEqual(browser.calls, [
            ("download", image, SMALL), ("download", refused, SMALL), ("download", large, SMALL),
            ("download", large, LARGE)])
        self.assertEqual((web.calls, web.limits), ([allowed_image, big_http], [SMALL, LARGE]))
        self.assertEqual((browser.closed, self.roots), (1, [self.root / "out"]))  # 프로필은 출력 폴더 아래
        self.assertEqual((updated[1]["server_filename"], updated[1]["format_by_header"], updated[1]["format_match"]),
                         ("a.hwp", "hwp", True))
        self.assertEqual(result["by_stage_status"], {
            "browser:saved": 2, "browser:too_large": 1, "browser_large:saved": 1, "http:saved": 1,
            "http_large:saved": 1})

    def test_personal_data_block_is_kept_and_not_fetched_another_way(self):
        # 2026-12-10 아트홀 3869: 원본 보기가 시청 개인정보 차단 화면(403)이었다. 다른 주소로 돌아가 받지 않고 사유를 남긴다.
        view = "https://www.anseong.go.kr/common/imgView.do?attachId=a&fileSn=f&mode=originView"
        row = {**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": view,
               "status": "skipped_robots"}
        other = lambda number, **fields: {**row, "event_id": f"e{number}", "official_url": f"{CITY_URL}&n={number}", **fields}  # noqa: E731
        large = other(3, status="too_large", fetch_method="browser", size_limit=attachments.MAX_BYTES)
        rows = [other(5, status="failed", fetch_method="http", reason="HTTP 404"),  # 차단을 보기 전에 처리한 줄
                row, large,  # 여러 공지가 같은 그림을 가리키고, 상태·단계가 서로 다르다.
                other(2, source_url=view + "#top", label="명단.pdf", personal_data_suspected=False),  # 조각만 다른 주소
                other(4, status="failed", fetch_method="http", reason="HTTP 503", retryable=True, attempts=1)]
        browser = FakeBrowser({view: ValueError(attachments.PERSONAL_BLOCK)})
        web = FakeWeb({})
        updated, _ = self.run_complete(rows, browser, web)
        observed = ("failed", attachments.PERSONAL_BLOCK, False, None, "browser", attachments.MAX_BYTES)
        fields = lambda row: (row["status"], row["reason"], row["retryable"], row.get("file"), row["fetch_method"],  # noqa: E731
                              row["size_limit"])
        self.assertEqual([fields(row) for row in updated], [observed] * 5)
        self.assertEqual(([url for _, url, _ in browser.calls], web.calls), ([view], []))
        self.assertTrue(updated[3]["personal_data_suspected"])  # 결과를 옮겨 받은 줄도 의심 표시를 다시 판정한다.
        _, result = self.run_complete(updated, browser)  # 다음 실행도 다시 받지 않는다.
        self.assertEqual(result["requested"], 0)
        # 차단 줄만 적고 멈춘 뒤 다시 실행해도(줄 순서와 무관하게) 같은 주소의 다른 줄은 요청 없이 차단을 본 단계 그대로 받는다.
        blocked = updated[1]
        for pair in ([blocked, large], [large, blocked]):
            resumed, result = self.run_complete(pair, browser)
            self.assertEqual((result["requested"], [fields(row) for row in resumed]), (0, [observed] * 2))
            # 보고서도 줄 순서와 무관하게 일반 403과 나눠 센다.
            self.assertEqual(attachments.summarize(pair)["unresolved_by_class"],
                             {f"image:failed:browser:{attachments.PERSONAL_BLOCK}:www.anseong.go.kr": 1})
        own = {**blocked, "event_id": "e8", "size_limit": attachments.LARGE_MAX_BYTES}  # 저마다 본 차단 단계는 그대로 둔다.
        resumed, _ = self.run_complete([blocked, own], browser)
        self.assertEqual([row["size_limit"] for row in resumed], [attachments.MAX_BYTES, attachments.LARGE_MAX_BYTES])
        self.assertEqual(len(browser.calls), 1)
        # 같은 주소가 그림·첨부 링크로 함께 막혔거나, 저장된 줄과 섞여도 줄 순서와 무관하게 같은 값으로 센다.
        as_link = {**blocked, "kind": "attachment", "event_id": "e6"}
        saved = {**blocked, "status": "saved", "reason": None, "sha256": "a" * 64, "file": "files/a.jpg", "bytes": 10,
                 "format_by_header": "jpeg", "event_id": "e7"}
        for pair in ([blocked, as_link], [as_link, blocked]):
            self.assertEqual(attachments.summarize(pair)["unresolved_by_class"],
                             {f"image:failed:browser:{attachments.PERSONAL_BLOCK}:www.anseong.go.kr": 1})
        for pair in ([blocked, saved], [saved, blocked]):
            report = attachments.summarize(pair)
            self.assertEqual((report["unresolved_by_class"], report["saved_items_by_stage"]), ({}, {"browser": 1}))
        # 같은 그림이 형식이 어긋난 채 저장된 줄과 막힌 줄로 있고 둘 다 의심 줄이어도 줄 순서와 무관하게 센다.
        listed = {**saved, "label": "명단.pdf", "format_by_extension": "pdf", "format_match": False}
        for pair in ([listed, {**blocked, "label": "명단.pdf"}], [{**blocked, "label": "명단.pdf"}, listed]):
            report = attachments.summarize(pair)
            self.assertEqual((report["failures_personal"], report["mismatches_personal"]), (0, 1))
        # 차단 주소는 `checked_url`이 다시 조립한 실제 요청 주소로 비교하고, 검사에 걸린 줄의 거부 결과는 그대로 둔다.
        form = "https://www.anseong.go.kr/common/form.pdf"
        rows = [{**row, "kind": "attachment", "source_url": form}, other(9, kind="attachment", source_url=form + "?"),
                other(10, kind="attachment", source_url=form + "#한글", status="rejected_url", reason="거부")]
        browser = FakeBrowser({form: ValueError(attachments.PERSONAL_BLOCK)})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual([(row["status"], row["reason"]) for row in updated],
                         [("failed", attachments.PERSONAL_BLOCK)] * 2 + [("rejected_url", "거부")])
        self.assertEqual([url for _, url, _ in browser.calls], [form])
        # 검사에 걸리는 주소에 차단 기록이 있어도(옛 manifest) 주소 없는 줄·외부 줄로 번지지 않는다.
        odd = [other(11, kind="attachment", source_url=form + "#한글", status="failed", reason=attachments.PERSONAL_BLOCK),
               other(12, kind="attachment", source_url="https://example.com/a.pdf", status="skipped_host"),
               other(13, kind="attachment", source_url=None, status="no_url")]
        updated, result = self.run_complete(odd, browser)
        self.assertEqual(([row["status"] for row in updated], result["requested"]), (["failed", "skipped_host", "no_url"], 0))
        self.assertEqual(attachments._reason_class("HTTP 403"), "HTTP 403")

    def test_current_robots_verdict_decides_the_method_of_every_retry(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "attachment", "label": "a.pdf", "source_url": CITY_IMAGE,
                 "status": "too_large", "fetch_method": "http", "size_limit": SMALL},
                {**self.base, "attachment_index": 2, "kind": "attachment", "label": "b.pdf", "source_url": CITY_FILE,
                 "status": "skipped_robots"}]
        browser = FakeBrowser({CITY_IMAGE: {"raw": b"%PDF-1.7 a", "final_url": CITY_IMAGE}})
        web = FakeWeb({CITY_FILE: b"%PDF-1.7 b"})
        updated, _ = self.run_complete(rows, browser, web)
        # robots가 막은 주소는 큰 파일 재시도도 브라우저로, 이제 허용된 주소는 HTTP로 받는다.
        self.assertEqual(browser.calls, [("download", CITY_IMAGE, LARGE)])
        self.assertEqual(web.calls, [CITY_FILE])
        self.assertEqual([row["fetch_method"] for row in updated], ["browser", "http"])

    def test_browser_interval_follows_crawl_delay(self):
        self.out.write("robots", "www.anseong.go.kr.txt", ROBOTS + b"Crawl-delay: 7\n")
        sleeps: list[float] = []
        write_manifest(self.out, [{**self.base, "attachment_index": 1, "kind": "image", "label": None,
                                   "source_url": CITY_IMAGE, "status": "skipped_robots"}])
        complete(self.out, browser_factory=lambda root: FakeBrowser({CITY_IMAGE: {"raw": PNG, "final_url": CITY_IMAGE}}),
                 fetch=FakeWeb({}), sleep=sleeps.append)
        self.assertEqual(sleeps, [7.0])

    def test_response_from_another_address_is_not_stored_and_fragments_are_normalized(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_robots"},
                {**self.base, "attachment_index": 2, "kind": "image", "label": None,
                 "source_url": CITY_IMAGE.replace(ATTACH_ID, "e" * 64) + "#top", "status": "skipped_robots"}]
        other = CITY_IMAGE.replace("mode=origin", "mode=ratio")  # 질의만 다른 앞 화면의 응답
        normalized = CITY_IMAGE.replace(ATTACH_ID, "e" * 64)
        browser = FakeBrowser({CITY_IMAGE: {"raw": PNG, "final_url": other},
                               rows[1]["source_url"]: {"raw": JPEG, "final_url": normalized}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual((updated[0]["status"], updated[0]["file"]), ("rejected_host", None))
        self.assertEqual((updated[1]["status"], updated[1]["final_url"]), ("saved", normalized))

    def test_personal_flag_uses_final_filename_and_report_hides_flagged_rows(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "attachment", "label": None, "source_url": CITY_FILE,
                 "status": "failed", "reason": "HTTP 403", "fetch_method": "http", "format_by_header": None},
                {**self.base, "attachment_index": 2, "kind": "attachment", "label": "공 시 송 달.hwp",
                 "source_url": CITY_IMAGE, "status": "skipped_robots"}]
        browser = FakeBrowser({
            CITY_FILE: {"raw": PNG, "disposition": 'attachment; filename="체납자 명단.pdf"', "final_url": CITY_FILE},
            CITY_IMAGE: BrowserError("브라우저 오류: WebDriverException")})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual([row["personal_data_suspected"] for row in updated], [True, True])
        report = summarize(updated)
        self.assertEqual((report["mismatches"], report["mismatches_personal"]), ({}, 1))
        self.assertEqual((report["unresolved_by_class"], report["failures_personal"]), ({}, 1))
        self.assertNotIn("체납", json.dumps(report, ensure_ascii=False))

    def test_report_alone_rejudges_old_rows_and_hides_free_text(self):
        old = [{**self.base, "board": "gosi", "attachment_index": 1, "kind": "attachment", "label": "홍길동 명단.hwp",
                "source_url": CITY_FILE, "status": "failed", "reason": "홍길동 파일 오류", "fetch_method": "http",
                "format_match": False, "server_filename": "홍길동.hwp", "file": "files/x.hwp",
                "personal_data_suspected": False}]
        report = summarize(old)
        text = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("홍길동", text)
        self.assertNotIn("files/", text)
        self.assertEqual(report["personal_data_suspected_rows"], 1)
        self.assertEqual((report["unresolved_by_class"], report["personal_rows_by_status"]), ({}, {"failed": 1}))

    def test_stored_personal_flag_survives_complete_and_flagged_rows_leave_no_names_hosts_or_sizes(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "attachment", "label": "안내.pdf", "source_url": CITY_FILE,
                 "status": "failed", "reason": "HTTP 403", "fetch_method": "http", "format_by_header": None,
                 "personal_data_suspected": True},  # 지금 낱말 규칙에는 걸리지 않지만 전에 표시된 줄
                {**self.base, "event_id": "e2", "official_url": "https://secret-host.example/x",
                 "board": "secret-host.example", "source_title": "명단 공고", "attachment_index": None,
                 "status": "page_skipped_host"}]
        raw = JPEG + b"x" * 12345
        browser = FakeBrowser({CITY_FILE: {"raw": raw, "disposition": 'attachment; filename="비밀파일.png"',
                                           "final_url": CITY_FILE}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual((updated[0]["status"], updated[0]["personal_data_suspected"]), ("saved", True))
        report = summarize(updated)
        text = json.dumps(report, ensure_ascii=False)
        for secret in ("비밀파일", "secret-host", "files/", str(len(raw))):
            self.assertNotIn(secret, text)
        self.assertEqual((report["personal_data_suspected_rows"], report["personal_data_suspected_files"],
                          report["mismatches_personal"], report["formats"], report["pages_by_board"]), (2, 1, 1, {}, {}))
        self.assertEqual(report["official_urls"], 2)  # 공지·원문 수는 개수만 전체로 센다.

    def test_one_failing_download_does_not_stop_the_rest_and_quit_errors_keep_the_manifest(self):
        second = CITY_IMAGE.replace(ATTACH_ID, "f" * 64)
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_robots"},
                {**self.base, "attachment_index": 2, "kind": "image", "label": None, "source_url": second,
                 "status": "skipped_robots"}]
        browser = FakeBrowser({CITY_IMAGE: RuntimeError("urllib3 ProtocolError"),
                               second: {"raw": PNG, "final_url": second}}, quit_error=RuntimeError("quit failed"))
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual([(row["status"], row.get("retryable")) for row in updated], [("failed", True), ("saved", False)])
        self.assertIn("RuntimeError", updated[0]["reason"])

    def test_transient_browser_failure_is_retried_on_the_next_run_up_to_the_limit(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_robots"}]
        browser = FakeBrowser({CITY_IMAGE: [SourceHTTPError(503, "브라우저"), {"raw": PNG, "final_url": CITY_IMAGE}]})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual((updated[0]["status"], updated[0]["retryable"], updated[0]["attempts"]), ("failed", True, 2))
        updated, _ = self.run_complete(updated, browser)  # 503 → 다음 실행 200
        self.assertEqual((updated[0]["status"], updated[0]["attempts"]), ("saved", 3))
        exhausted = {**updated[0], "status": "failed", "retryable": True, "attempts": attachments.MAX_ATTEMPTS}
        _, result = self.run_complete([exhausted], FakeBrowser({}))
        self.assertEqual(result["requested"], 0)

    def test_saved_rows_are_never_requested_again(self):
        # 예전 방식의 브라우저 저장 줄(같은 해시가 두 주소, 파일 없음 포함)도 보완 단계는 다시 받거나 바꾸지 않는다.
        digest = hashlib.sha256(PNG).hexdigest()
        second = CITY_IMAGE.replace(ATTACH_ID, "f" * 64)
        old = {**self.base, "kind": "image", "label": None, "status": "saved", "fetch_method": "browser",
               "size_limit": SMALL, "file": f"files/{digest}.png", "sha256": digest, "bytes": len(PNG),
               "format_by_header": "png"}
        rows = [{**old, "attachment_index": 1, "source_url": CITY_IMAGE, "final_url": CITY_IMAGE},
                {**old, "attachment_index": 2, "source_url": second, "final_url": second}]
        rows[0].update(robots=None, personal_data_suspected=False, label="명단.png")  # 지금 판정과 다른 옛 값
        browser = FakeBrowser({})
        updated, result = self.run_complete(rows, browser)
        self.assertEqual((result["requested"], browser.calls, self.roots), (0, [], []))
        self.assertEqual(updated, rows)  # 저장 줄은 어떤 필드도 바꾸지 않는다.

    def test_only_session_errors_count_and_the_third_is_recorded_before_stopping(self):
        urls = [CITY_IMAGE.replace(ATTACH_ID, letter * 64) for letter in "abcd"]
        rows = [{**self.base, "attachment_index": number, "kind": "image", "label": None, "source_url": url,
                 "status": "skipped_robots"} for number, url in enumerate(urls, 1)]
        # 서버 5xx·시간 초과는 세션을 버리지 않고 그 줄의 일시 실패로만 남는다.
        browser = FakeBrowser({urls[0]: SourceHTTPError(503, "브라우저"),
                               urls[1]: ValueError("브라우저 응답의 대기 시간을 초과했습니다."),
                               urls[2]: SourceHTTPError(500, "브라우저"), urls[3]: {"raw": PNG, "final_url": urls[3]}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual([(row["status"], row.get("retryable")) for row in updated],
                         [("failed", True), ("failed", True), ("failed", True), ("saved", False)])
        self.assertEqual((browser.closed, len(self.roots)), (1, 1))
        # 세션 오류가 세 번 이어지면 세 번째 결과·방법·횟수까지 적고 멈춘다. 뒤 줄은 그대로다.
        sessions = [FakeBrowser({url: BrowserError("브라우저 오류: WebDriverException") for url in urls})
                    for _ in range(3)]
        started = iter(sessions)
        write_manifest(self.out, rows)
        with self.assertRaisesRegex(BrowserError, "거듭"):
            complete(self.out, browser_factory=lambda root: next(started), fetch=FakeWeb({}), sleep=lambda _: None)
        self.assertEqual([(row["status"], row.get("fetch_method"), row.get("attempts")) for row in read_manifest(self.out)], [
            ("failed", "browser", 2), ("failed", "browser", 2), ("failed", "browser", 2), ("skipped_robots", None, None)])
        self.assertEqual([session.closed for session in sessions], [1, 1, 1])

    def test_three_redirects_are_per_item_refusals_and_the_fourth_is_fetched(self):
        urls = [CITY_IMAGE.replace(ATTACH_ID, letter * 64) for letter in "abcd"]
        rows = [{**self.base, "attachment_index": number, "kind": "image", "label": None, "source_url": url,
                 "status": "skipped_robots"} for number, url in enumerate(urls, 1)]
        redirect = RejectedHost("리디렉션 응답은 따르지 않습니다.")
        browser = FakeBrowser({urls[0]: redirect, urls[1]: redirect, urls[2]: redirect,
                               urls[3]: {"raw": PNG, "final_url": urls[3]}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual([(row["status"], row["retryable"]) for row in updated],
                         [("rejected_host", False)] * 3 + [("saved", False)])
        self.assertEqual((browser.closed, [_plan(row) for row in updated[:3]]), (1, [None] * 3))  # 세션 유지, 재시도 없음

    def test_a_received_response_resets_the_session_error_count_even_if_saving_fails(self):
        urls = [CITY_IMAGE.replace(ATTACH_ID, letter * 64) for letter in "abcde"]
        rows = [{**self.base, "attachment_index": number, "kind": "image", "label": None, "source_url": url,
                 "status": "skipped_robots"} for number, url in enumerate(urls, 1)]
        session = BrowserError("브라우저 오류: WebDriverException")
        browser = FakeBrowser({urls[0]: session, urls[1]: {"raw": JPEG, "final_url": urls[1]}, urls[2]: session,
                               urls[3]: session, urls[4]: {"raw": PNG, "final_url": urls[4]}})
        real_store = OutputDir.store

        def store(out, name, data):
            if data == JPEG:
                raise OSError("디스크가 가득 찼습니다")  # 브라우저는 응답했고 로컬 저장만 실패
            return real_store(out, name, data)

        with patch.object(OutputDir, "store", store):
            updated, _ = self.run_complete(rows, browser)
        self.assertEqual([row["status"] for row in updated], ["failed"] * 4 + ["saved"])
        self.assertIn("OSError", updated[1]["reason"])

    def test_browser_that_cannot_start_stops_without_touching_rows(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_robots"}]
        write_manifest(self.out, rows)

        def cannot_start(root):
            raise BrowserError("브라우저를 띄울 수 없습니다: ModuleNotFoundError: No module named 'selenium'")

        with self.assertRaisesRegex(BrowserError, "띄울 수 없습니다"):
            complete(self.out, browser_factory=cannot_start, fetch=FakeWeb({}), sleep=lambda _: None)
        row = read_manifest(self.out)[0]
        self.assertEqual((row["status"], row.get("attempts"), row.get("reason")), ("skipped_robots", None, None))


class ReportTest(unittest.TestCase):
    def test_old_manifest_is_reported_in_full_without_writing_or_leaking(self):
        root = private_root(self.enterContext(TemporaryDirectory()))
        old = root / "old"
        old.mkdir(mode=0o700)
        base = {"event_id": "e0", "document_version_id": "v1", "official_url": CITY_URL, "board": "city",
                "source_title": "합성 공지"}
        rows = [  # 옛 형식 필드(absent_since·stale)와 자유 형식 사유·표기 이름이 섞인 줄
            {**base, "attachment_index": 1, "kind": "attachment", "label": "공개숨긴표기.pdf", "source_url": CITY_FILE,
             "status": "failed", "reason": "서식 내부 오류 문구", "fetch_method": "http", "absent_since": "2026-12-01",
             "format_match": False, "format_by_extension": "pdf", "format_by_header": "html"},
            {**base, "attachment_index": 2, "kind": "image", "label": None, "source_url": CITY_IMAGE,
             "status": "saved", "sha256": "a" * 64, "file": "files/a.png", "bytes": 10, "format_by_header": "png",
             "stale": True, "personal_data_suspected": False},
            {**base, "event_id": "e1", "official_url": "https://secret-host.example/x", "board": "secret-host.example",
             "source_title": "명단", "attachment_index": None, "status": "page_failed", "reason": "비공개 사유"},
            # 확인하지 않은 --extra-url 호스트(의심 표시 없음)도 그대로 싣지 않는다.
            {**base, "event_id": None, "document_version_id": None, "official_url": "https://담당자 예시/공지",
             "board": "담당자 예시", "source_title": None, "attachment_index": None, "status": "page_skipped_host"}]
        (old / "manifest.jsonl").write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                                            encoding="utf-8")
        before = sorted(path.name for path in old.iterdir())
        stdout = BytesIO()
        with patch.object(attachments, "main_private_root", return_value=root), \
                patch("sys.argv", ["attachments", "report", "--out", str(old)]), \
                patch("sys.stdout", new=__import__("io").TextIOWrapper(stdout, encoding="utf-8")) as text:
            self.assertEqual(attachments.main(), 0)
            text.flush()
        report = json.loads(stdout.getvalue())
        self.assertEqual(sorted(path.name for path in old.iterdir()), before)  # 아무것도 만들거나 쓰지 않는다.
        output_text = json.dumps(report, ensure_ascii=False)
        for secret in ("공개숨긴표기", "서식 내부", "비공개 사유", "secret-host", "files/", CITY_FILE, "담당자"):
            self.assertNotIn(secret, output_text)
        self.assertEqual(report["pages_by_board"], {"city": 1, "기타 호스트": 1})
        self.assertEqual(report["unresolved_by_class"], {"attachment:failed:http:기타:www.anseong.go.kr": 1})
        self.assertEqual(report["mismatches"], {"attachment:pdf->html:www.anseong.go.kr": 1})
        self.assertEqual((report["saved_files"], report["personal_rows_by_status"]), (1, {"page_failed": 1}))
        # --expect는 SHA-256만 받고, 받은 값을 다시 출력하지 않는다.
        errors = __import__("io").StringIO()
        with patch.object(attachments, "main_private_root", return_value=root), patch("sys.stderr", new=errors), \
                patch("sys.argv", ["attachments", "report", "--out", str(old), "--expect", "/example/notice.pdf"]), \
                self.assertRaises(SystemExit) as stopped:
            attachments.main()
        self.assertEqual(stopped.exception.code, 1)
        self.assertNotIn("/example/notice.pdf", errors.getvalue())
        # manifest가 없으면 빈 결과가 아니라 실패다.
        (root / "empty").mkdir(mode=0o700)
        with patch.object(attachments, "main_private_root", return_value=root), \
                patch("sys.argv", ["attachments", "report", "--out", str(root / "empty")]):
            self.assertEqual(attachments.main(), 1)
        self.assertEqual(list((root / "empty").iterdir()), [])


class ChromeDownloaderTest(unittest.TestCase):
    def test_context_is_served_by_the_collector_and_other_documents_are_blocked(self):
        driver = FakeDriver([fetched(CITY_IMAGE, PNG), fetched(CITY_FILE, JPEG)])
        devtools = FakeDevTools(driver, others=["https://www.anseong.go.kr/robots.txt"])
        browser = chrome(driver, devtools)
        self.assertIn(("Browser.setDownloadBehavior", {"behavior": "deny"}), driver.cdp)
        self.assertIn(("Fetch.enable", {"patterns": [
            {"urlPattern": "*", "resourceType": "Document", "requestStage": "Request"}]}), devtools.calls)
        got = browser.download(CITY_IMAGE, SMALL)
        self.assertEqual((got["raw"], got["final_url"]), (PNG, CITY_IMAGE))
        browser.download(CITY_FILE, SMALL)
        target = f"https://www.anseong.go.kr{CONTEXT_PATH}"
        # 네트워크로 나가는 문서 탐색이 없다: 빈 문서는 수집기가 응답하고 다른 문서 요청은 막는다.
        self.assertEqual(driver.gets, [])
        self.assertEqual([method for method, _ in devtools.sent], ["Fetch.failRequest", "Fetch.fulfillRequest"])
        self.assertEqual([params for method, params in devtools.calls if method == "Page.navigate"], [{"url": target}])
        self.assertEqual([args[:2] for _, args in driver.async_calls], [(CITY_IMAGE, SMALL), (CITY_FILE, SMALL)])
        self.assertEqual(driver.async_calls[0][1][2], int(attachments.transfer_seconds(SMALL) * 1000))

    def test_response_for_another_address_is_rejected(self):
        stale = CITY_IMAGE.replace("mode=origin", "mode=ratio")
        browser = chrome(FakeDriver([fetched(stale, PNG)]))
        with self.assertRaises(RejectedHost):
            browser.download(CITY_IMAGE, SMALL)

    def test_size_limit_timeout_status_and_driver_errors(self):
        browser = chrome(FakeDriver([{"status": 200, "url": CITY_IMAGE, "too_large": SMALL + 1}, {"timeout": True},
                                     {"status": 503, "url": CITY_IMAGE, "body": ""},
                                     {"status": 404, "url": CITY_IMAGE, "body": ""}, DriverError("boom"),
                                     RuntimeError("urllib3 ProtocolError"), {"error": "TypeError: Failed to fetch"}]))
        with self.assertRaisesRegex(ValueError, "허용 크기를 초과"):
            browser.download(CITY_IMAGE, SMALL)
        with self.assertRaisesRegex(ValueError, "대기 시간을 초과했습니다.$") as caught:
            browser.download(CITY_IMAGE, SMALL)
        self.assertTrue(attachments._transient(caught.exception))
        with self.assertRaises(SourceHTTPError) as caught:
            browser.download(CITY_IMAGE, SMALL)
        self.assertTrue(attachments._transient(caught.exception))  # 5xx는 다음 실행에서 다시 시도한다.
        with self.assertRaisesRegex(ValueError, "HTTP 404"):
            browser.download(CITY_IMAGE, SMALL)
        for _ in range(2):  # 드라이버·연결 예외만 세션 오류다.
            with self.assertRaises(BrowserError):
                browser.download(CITY_IMAGE, SMALL)
        # fetch 전송 실패는 그 항목의 일시 실패(세션 오류 아님), 리디렉션은 그 첨부의 거부다.
        with self.assertRaises(ValueError) as caught:
            browser.download(CITY_IMAGE, SMALL)
        self.assertNotIsInstance(caught.exception, BrowserError)
        self.assertTrue(attachments._transient(caught.exception))
        browser.driver.scripts.append({"redirect": True})
        with self.assertRaisesRegex(RejectedHost, "리디렉션"):
            browser.download(CITY_IMAGE, SMALL)

    def test_personal_data_block_page_is_told_apart_from_other_403(self):
        page = "<html><head><title>L7 - 개인정보보호 차단 안내</title></head><body>차단</body></html>".encode()
        browser = chrome(FakeDriver([{"status": 403, "url": CITY_IMAGE, "body": base64.b64encode(page).decode()},
                                     {"status": 403, "url": CITY_IMAGE, "body": base64.b64encode(b"Forbidden").decode()},
                                     {"status": 200, "url": CITY_IMAGE, "body": base64.b64encode(page).decode()}]))
        with self.assertRaisesRegex(ValueError, f"^{attachments.PERSONAL_BLOCK}$"):
            browser.download(CITY_IMAGE, SMALL)
        with self.assertRaisesRegex(ValueError, "^HTTP 403$"):
            browser.download(CITY_IMAGE, SMALL)
        self.assertEqual(browser.download(CITY_IMAGE, SMALL)["raw"], page)  # 200이면 문구가 있어도 차단 화면이 아니다.

    def test_context_must_be_plain_text_and_its_timeouts_are_transient(self):
        with self.assertRaisesRegex(ValueError, "빈 문서를 확인할 수 없습니다"):
            chrome(FakeDriver(content_type="text/html")).download(CITY_IMAGE, SMALL)

        class SlowDevTools(FakeDevTools):
            def pump(self, on_event, until, timeout):
                raise BrowserError("DevTools 응답을 기다리다 시간을 초과했습니다.")

        class ClosedDevTools(FakeDevTools):
            def call(self, method, params=None, on_event=lambda message: None):
                if method == "Page.navigate":
                    raise ValueError("DevTools 연결이 끊겼습니다.")
                return super().call(method, params, on_event)

        for tools in (SlowDevTools, ClosedDevTools):  # 빈 문서·DevTools 오류는 모두 세션 오류다.
            driver = FakeDriver()
            with self.subTest(tools.__name__), self.assertRaises(BrowserError):
                chrome(driver, tools(driver)).download(CITY_IMAGE, SMALL)
        with self.assertRaises(ValueError):
            chrome(FakeDriver()).download("https://www.anseong.go.kr:8443/x", SMALL)

    def test_setup_failure_closes_the_started_browser(self):
        class BrokenDevTools(FakeDevTools):
            def call(self, method, params=None, on_event=lambda message: None):
                if method == "Fetch.enable":
                    raise ValueError("DevTools Fetch.enable 오류")
                return super().call(method, params, on_event)

        driver = FakeDriver()
        with self.assertRaisesRegex(ValueError, "Fetch.enable"):
            chrome(driver, BrokenDevTools(driver))
        self.assertEqual(driver.quits, 1)

        class BrokenDriver(FakeDriver):
            def execute_cdp_cmd(self, name, params):
                raise DriverError("세션 없음")

        driver = BrokenDriver()
        with self.assertRaisesRegex(BrowserError, "띄울 수 없습니다: DriverError"):  # main이 실패로 알릴 수 있는 오류
            chrome(driver)
        self.assertEqual(driver.quits, 1)

    def test_quit_removes_only_its_own_profile(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        profile = root / ".chrome-x"
        (profile / "cache").mkdir(parents=True)
        browser = chrome(FakeDriver())
        browser.profile = profile
        browser.quit()
        self.assertEqual(list(root.iterdir()), [])

    def test_selenium_manager_is_kept_offline(self):
        class Stop(Exception):
            pass

        with patch.dict(os.environ, {}, clear=False), patch.object(attachments, "public_address", side_effect=Stop):
            os.environ.pop("SE_OFFLINE", None)
            with self.assertRaises(BrowserError):  # selenium이 없거나(시스템 Python) 이름 해석에서 멈춘다.
                ChromeDownloader(Path(self.enterContext(TemporaryDirectory())))
            self.assertEqual((os.environ.get("SE_OFFLINE"), os.environ.get("SE_AVOID_STATS")), ("true", "true"))


_NODE_HARNESS = r"""
const script = process.env.SCRIPT, scenario = process.env.SCENARIO;
const state = {requests: [], cancelled: 0};
const reader = (chunks) => ({
  read: async () => chunks.length ? {done: false, value: new Uint8Array(chunks.shift())} : {done: true},
  cancel: async () => { state.cancelled += 1; },
});
globalThis.fetch = (url, options) => {
  state.requests.push({url, redirect: options.redirect, signal: Boolean(options.signal)});
  const headers = (values) => ({get: (name) => values[name.toLowerCase()] ?? null});
  if (scenario === "timeout") {
    return new Promise((_, reject) => options.signal.addEventListener("abort", () => {
      const error = new Error("aborted"); error.name = "AbortError"; reject(error); }));
  }
  if (scenario === "redirect") return Promise.resolve({type: "opaqueredirect", status: 0, url: "", headers: headers({})});
  const declared = scenario === "declared" ? {"content-length": "99"} : {"content-type": "image/png"};
  const chunks = scenario === "ok" ? [[65, 66], [67]] : [[1, 2, 3, 4, 5, 6], [7, 8, 9, 10, 11, 12]];
  return Promise.resolve({type: "basic", status: 200, url, headers: headers(declared), body: {getReader: () => reader(chunks)}});
};
new Function(script)("https://www.anseong.go.kr/x?a=1", 10, scenario === "timeout" ? 30 : 5000,
                     (result) => console.log(JSON.stringify({result, state})));
"""


@unittest.skipUnless(shutil.which("node"), "Node.js가 필요합니다.")
class BrowserFetchScriptTest(unittest.TestCase):
    """_BROWSER_FETCH를 Node(20+)에서 가짜 fetch·스트림에 물려 실제로 실행한다."""

    def run_script(self, scenario: str) -> dict:
        completed = subprocess.run(["node", "-e", _NODE_HARNESS], capture_output=True, text=True, timeout=30,
                                   env={**os.environ, "SCRIPT": attachments._BROWSER_FETCH, "SCENARIO": scenario})
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_requests_the_given_url_without_following_redirects(self):
        got = self.run_script("ok")
        self.assertEqual(got["state"]["requests"],
                         [{"url": "https://www.anseong.go.kr/x?a=1", "redirect": "manual", "signal": True}])
        self.assertEqual((got["result"]["url"], base64.b64decode(got["result"]["body"])),
                         ("https://www.anseong.go.kr/x?a=1", b"ABC"))
        self.assertEqual(self.run_script("redirect")["result"], {"redirect": True})

    def test_cancels_when_declared_or_streamed_size_passes_the_limit(self):
        for scenario, size in (("declared", 99), ("stream", 12)):
            with self.subTest(scenario=scenario):
                got = self.run_script(scenario)
                self.assertEqual((got["result"]["too_large"], got["state"]["cancelled"]), (size, 1))

    def test_aborts_the_request_when_the_time_runs_out(self):
        self.assertEqual(self.run_script("timeout")["result"], {"timeout": True})


class DevToolsSocketTest(unittest.TestCase):
    def test_masks_client_frames_and_answers_calls_after_events(self):
        client, server = socket.socketpair()
        received = {}

        def serve():
            request = b""
            while b"\r\n\r\n" not in request:
                request += server.recv(4096)
            key = next(line.split(b": ")[1] for line in request.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key"))
            accept = base64.b64encode(hashlib.sha1(key + attachments._WEBSOCKET_GUID.encode()).digest())
            server.sendall(b"HTTP/1.1 101 Switching Protocols\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n")
            header = server.recv(2)
            size = header[1] & 0x7F
            mask = server.recv(4)
            payload = bytes(byte ^ mask[index % 4] for index, byte in enumerate(server.recv(size)))
            received.update(masked=bool(header[1] & 0x80), message=json.loads(payload))
            for message in ({"method": "Fetch.requestPaused", "params": {}}, {"id": 1, "result": {"ok": True}}):
                data = json.dumps(message).encode()
                server.sendall(bytes([0x81, len(data)]) + data)

        thread = threading.Thread(target=serve)
        thread.start()
        devtools = DevToolsSocket("ws://127.0.0.1:9/devtools/page/x", connection=client)
        events = []
        self.assertEqual(devtools.call("Page.enable", on_event=events.append), {"ok": True})
        thread.join()
        self.assertEqual((received["masked"], received["message"]["method"]), (True, "Page.enable"))
        self.assertEqual(events, [{"method": "Fetch.requestPaused", "params": {}}])
        devtools.close()
        server.close()
        with self.assertRaises(ValueError):
            DevToolsSocket("ws://example.com:9/devtools/page/x")


def dripping_connection(response: bytes, interval: float):
    """응답을 interval마다 1바이트씩 보내는 로컬 소켓 쌍에 붙는 연결(네트워크 없음)."""
    client, server = socket.socketpair()

    def serve():
        with server:
            server.recv(65536)  # 요청
            try:
                for byte in response:
                    server.sendall(bytes([byte]))
                    threading.Event().wait(interval)
            except OSError:  # 수집기가 끊음
                pass

    threading.Thread(target=serve, daemon=True).start()

    class Connection(official_web.HTTPSConnection):
        def connect(self):
            self.sock = client

    return Connection


class TransferDeadlineTest(unittest.TestCase):
    def fetch(self, response: bytes, interval: float, seconds: float):
        started = time.monotonic()
        try:
            return official_web._fetch("GET", "/x", None, SMALL, source="합성", connection_class=dripping_connection(
                response, interval), deadline=time.monotonic() + seconds)
        finally:
            self.elapsed = time.monotonic() - started

    def test_slow_headers_or_body_stop_at_the_deadline(self):
        head = b"HTTP/1.1 200 OK\r\nX-Pad: " + b"a" * 400 + b"\r\nContent-Length: 4\r\n\r\nbody"
        chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + b"1\r\nx\r\n" * 400 + b"0\r\n\r\n"
        declared = b"HTTP/1.1 200 OK\r\nContent-Length: 400\r\n\r\n" + b"x" * 400
        until_close = b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + b"x" * 400  # 끊기면 짧은 본문이 정상처럼 끝난다.
        for name, response in (("머리", head), ("청크 본문", chunked), ("길이 있는 본문", declared),
                               ("길이 없는 본문", until_close)):
            with self.subTest(name), patch.object(official_web, "_TIMEOUT", 5):
                with self.assertRaisesRegex(ValueError, "대기 시간을 초과했습니다"):
                    self.fetch(response, 0.02, 0.5)  # 다 오려면 8초 넘게 걸린다.
                self.assertLess(self.elapsed, 2)

    def test_complete_response_within_the_deadline_is_returned(self):
        self.assertEqual(self.fetch(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok", 0.001, 10), b"ok")

    def test_attachment_fetch_passes_a_limit_proportional_deadline(self):
        with patch.object(attachments, "_fetch", return_value=b"ok") as fetch, \
                patch.object(attachments.time, "monotonic", return_value=1000.0):
            attachments.fetch_url(CITY_FILE, {}, LARGE)
        self.assertEqual(fetch.call_args.kwargs["deadline"], 1000.0 + attachments.transfer_seconds(LARGE))
        self.assertGreater(attachments.transfer_seconds(LARGE), attachments.transfer_seconds(SMALL))


class ConnectionSafetyTest(unittest.TestCase):
    def test_checked_url_rejects_ambiguous_forms_and_rebuilds(self):
        hosts = frozenset({"www.anseong.go.kr"})
        self.assertEqual(checked_url("https://www.anseong.go.kr/cmm/fms/FileDown.do?a=1#frag", hosts),
                         "https://www.anseong.go.kr/cmm/fms/FileDown.do?a=1")
        for url in ("https://evil.example\\@www.anseong.go.kr/x", "https://www.anseong.go.kr\\@evil.example/x",
                    "https://user:pass@www.anseong.go.kr/x", "https://@www.anseong.go.kr/x",
                    "https://www.anseong.go.kr:8443/x", "https://www.anseong.go.kr:443/x",
                    "http://www.anseong.go.kr/x", "https://evil.example/x", "https://[www.anseong.go.kr/x",
                    "https://www.anseong.go.kr/a b", "https://www.anseong.go.kr/\tx", "https://www.anseong.go.kr/\x00",
                    "https://WWW.anseong.go.kr/x", "https://www.anseong.go.kr/한글", "file:///etc/hosts", None):
            with self.subTest(url=url), self.assertRaises(ValueError):
                checked_url(url, hosts)

    def test_public_address_rejects_private_or_mixed_answers(self):
        def answers(*addresses):
            return lambda *args, **kwargs: [(2, 1, 6, "", (address, 443)) for address in addresses]

        for addresses in (("203.0.113.9",), ("127.0.0.1",), ("10.0.0.5",), ("8.8.8.8", "192.168.0.1"), ("::1",),
                          ("169.254.1.1",)):
            with self.subTest(addresses=addresses), patch.object(attachments.socket, "getaddrinfo",
                                                                 answers(*addresses)):
                with self.assertRaises(RejectedHost):
                    public_address("www.anseong.go.kr")
        with patch.object(attachments.socket, "getaddrinfo", answers("8.8.8.8", "1.1.1.1")):
            self.assertEqual(public_address("www.anseong.go.kr"), "8.8.8.8")

    def test_pinned_connection_uses_the_checked_address_with_the_host_name(self):
        opened = {}

        class Context:
            def wrap_socket(self, sock, server_hostname):
                opened["sni"] = server_hostname
                return sock

        connection = PinnedHTTPSConnection("www.anseong.go.kr", context=Context())
        with patch.object(attachments, "public_address", return_value="8.8.8.8"), \
                patch.object(attachments.socket, "create_connection",
                             side_effect=lambda address, *args: opened.setdefault("address", address)):
            connection.connect()
        self.assertEqual(opened, {"address": ("8.8.8.8", 443), "sni": "www.anseong.go.kr"})
        with self.assertRaises(RejectedHost):
            PinnedHTTPSConnection("www.anseong.go.kr", 8443, context=Context()).connect()

    def test_browser_arguments_pin_addresses_and_block_other_ports_and_names(self):
        profile = Path("/out/.chrome-x")
        arguments = browser_arguments({"a.example": "8.8.8.8", "b.example": "2001:4860:4860::8888"}, profile)
        # 프로필·디스크 캐시는 출력 폴더 아래 임시 폴더에 둔다.
        self.assertIn("--user-data-dir=/out/.chrome-x", arguments)
        self.assertIn("--disk-cache-dir=/out/.chrome-x/cache", arguments)
        self.assertIn("--host-resolver-rules=MAP a.example 8.8.8.8, MAP b.example [2001:4860:4860::8888], "
                      "MAP * ~NOTFOUND", arguments)
        self.assertIn("--proxy-bypass-list=https://a.example:443;https://b.example:443;<-loopback>", arguments)
        self.assertIn("--proxy-server=http://127.0.0.1:1", arguments)
        self.assertEqual(attachments._BROWSER_PREFS["webrtc.ip_handling_policy"], "disable_non_proxied_udp")
        self.assertEqual(attachments._BROWSER_PREFS["profile.managed_default_content_settings.images"], 2)


if __name__ == "__main__":
    unittest.main()
