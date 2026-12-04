import base64
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from processing.collection import attachments
from processing.collection.attachments import (
    BrowserError, ChromeDownloader, OutputDir, PinnedHTTPSConnection, RejectedHost, browser_arguments, checked_url,
    click_url, collect, complete, detect_format, disposition_name, name_format, page_media, public_address,
    read_manifest, summarize, write_manifest, zip_entries,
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
THUMBNAIL = "https://www.anseong.go.kr/api/v1/event/image/view.do?attachId=FILE_1"
ROBOTS = b"User-agent: *\nDisallow: /common/\n"
JPEG = b"\xff\xd8\xff\xe0synthetic"
SMALL, LARGE = attachments.MAX_BYTES, attachments.LARGE_MAX_BYTES


def package(entries: dict[str, bytes], compression=ZIP_DEFLATED) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w", compression) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return stream.getvalue()


def ole(*names: str, body: bytes = b"") -> bytes:
    """머리·FAT 섹터 하나·디렉터리 섹터 하나만 있는 최소 OLE 복합 문서(512바이트 섹터)."""
    header = bytearray(512)
    header[0:8], header[28:30], header[30:32] = OLE, b"\xfe\xff", (9).to_bytes(2, "little")
    header[48:52] = (1).to_bytes(4, "little")  # 디렉터리는 섹터 1
    header[76:80] = (0).to_bytes(4, "little")  # FAT는 섹터 0
    header[80:512] = b"\xff" * 432
    fat = bytearray(b"\xff" * 512)
    fat[0:4], fat[4:8] = (0xFFFFFFFD).to_bytes(4, "little"), (0xFFFFFFFE).to_bytes(4, "little")
    directory = bytearray(512)
    for index, name in enumerate(("Root Entry", *names)):
        encoded = (name + "\0").encode("utf-16-le")
        directory[index * 128:index * 128 + len(encoded)] = encoded
        directory[index * 128 + 64:index * 128 + 66] = len(encoded).to_bytes(2, "little")
    return bytes(header + fat + directory) + body


def event_page(*rows) -> bytes:
    return json.dumps({"success": True, "list": list(rows)}, ensure_ascii=False).encode()


def private_root(temporary: str) -> Path:
    root = Path(temporary).resolve() / "data" / "private"
    root.parent.mkdir()
    root.mkdir(mode=0o700)
    return root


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
    def __init__(self, responses: dict):
        self.responses = responses
        self.calls: list[tuple] = []
        self.closed = 0

    def _answer(self, key):
        response = self.responses[key]
        if isinstance(response, list):
            response = response.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def download(self, url, limit):
        self.calls.append(("download", url, limit))
        return self._answer(url)

    def click(self, page_url, label):
        self.calls.append(("click", page_url, label))
        return self._answer((page_url, label))

    def quit(self):
        self.closed += 1


class DriverError(Exception):
    pass


class FakeDriver:
    """ChromeDownloader가 쓰는 WebDriver 부분만 흉내 낸다. 비동기 스크립트 결과는 차례로 돌려준다."""

    def __init__(self, scripts=(), content_type="text/plain", fail_get=(), redirects=None):
        self.scripts = list(scripts)
        self.content_type = content_type
        self.fail_get = set(fail_get)
        self.redirects = redirects or {}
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

    def get(self, url):
        self.gets.append(url)
        if url in self.fail_get:
            raise DriverError("net::ERR_PROXY_CONNECTION_FAILED")
        self.current_url = self.redirects.get(url, url)

    def execute_script(self, script):
        return self.content_type

    def execute_async_script(self, script, *args):
        self.async_calls.append((script, args))
        result = self.scripts.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def quit(self):
        pass


def chrome(driver: FakeDriver) -> ChromeDownloader:
    return ChromeDownloader(driver=driver, error=DriverError, sleep=lambda _: None)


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
                              (b"\x00\x01\x02binary", "unknown")):
            with self.subTest(raw=raw[:20]):
                self.assertEqual(detect_format(raw), expected)

    def test_ole_kind_comes_from_directory_names_not_body_text(self):
        self.assertEqual(detect_format(ole("WordDocument", body=b"HWP Document File")), "doc")
        self.assertEqual(detect_format(OLE + b"\x00" * 600 + b"HWP Document File"), "ole")
        self.assertEqual(detect_format(ole("WordDocument", "FileHeader")), "ole")  # 둘이 겹치면 정하지 않는다.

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
    def test_board_page_uses_existing_media_parser(self):
        parser, items, failure = page_media(CITY_URL, city_notice())
        self.assertEqual((parser, failure), ("city", None))
        self.assertEqual([(item["kind"], item["label"]) for item in items],
                         [("image", None), ("attachment", "합성안내.hwpx [1 KByte]")])
        self.assertEqual(items[1]["source_url"], CITY_FILE)

    def test_rejected_board_page_falls_back_to_generic_links_with_reason(self):
        parser, items, failure = page_media(CITY_URL, city_notice(view=None))
        self.assertEqual(parser, "generic")
        self.assertIn("게시판", failure)
        self.assertEqual([(item["kind"], item["source_url"]) for item in items][1], ("attachment", CITY_FILE))

    def test_generic_links_use_edu_context_and_gosi_download_script(self):
        html = (f"<a href=\"#\" onclick=\"fn_egov_downFile('{ATTACH_ID}', '{FILE_SN}'); return false;\">가.pdf</a>"
                "<a href=\"javascript:goDownload('공고.hwpx', '공고_1.hwpx', '/up/2026')\">공고.hwpx</a>"
                "<a href=\"javascript:goDownload('a&b.hwp', 'x', '/y')\">위험</a><a href=\"/other\">무관</a>").encode()
        _, items, _ = page_media("https://www.anseong.go.kr/edu/portal/other/view.do?idx=1", html)
        self.assertEqual(items[0]["source_url"],
                         f"https://www.anseong.go.kr/edu/cmm/fms/FileDown.do?atchFileId={ATTACH_ID}&fileSn={FILE_SN}")
        self.assertTrue(items[1]["source_url"].startswith("https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?"))
        self.assertEqual((items[2]["label"], items[2]["source_url"]), ("위험", None))
        self.assertEqual(len(items), 3)

    def test_gosi_page_reads_attachments_without_listing_row(self):
        parser, items, failure = page_media(GOSI_URL, gosi_detail().encode())
        self.assertEqual((parser, failure), ("gosi", None))
        self.assertEqual(items, [{key: item[key] for key in ("kind", "source_url", "label")}
                                 for item in parse_gosi_attachments(gosi_detail(), notice_id="75365")])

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

    def test_event_detail_and_api_rows(self):
        raw = json.dumps({"idx": 1, "attachId": "c" * 64, "attachFileSn": FILE_SN}).encode()
        _, items, _ = page_media("https://www.anseong.go.kr/event/program/popup/detail.do?idx=1", raw)
        self.assertEqual(items[0]["source_url"],
                         f"https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId={'c' * 64}&fileSn={FILE_SN}")
        row = {"IDX": 7, "TITLE": "합성  행사", "ATTACH_ID": "FILE_1", "THUMBNAIL": THUMBNAIL}
        _, items, note = page_media(EVENT_API_URL, event_page(), title="합성 행사", event_rows=[row])
        self.assertEqual(items, [{"kind": "attachment", "source_url": THUMBNAIL, "label": None}])
        self.assertIn("전체 쪽", note)  # 원문 쪽이 아니라 보관 전체에서 찾았다는 표시
        _, items, note = page_media(EVENT_API_URL, event_page({**row, "ATTACH_ID": None}), title="합성 행사")
        self.assertEqual((items, note), ([], None))
        # 같은 제목의 반복 행사는 첨부가 모두 같으면 받고, 다르면 고르지 않는다.
        _, items, _ = page_media(EVENT_API_URL, event_page(row, {**row, "IDX": 8}), title="합성 행사")
        self.assertEqual(items, [{"kind": "attachment", "source_url": THUMBNAIL, "label": None}])
        with self.assertRaises(ValueError):
            page_media(EVENT_API_URL, event_page(row, {**row, "IDX": 8, "ATTACH_ID": None}), title="합성 행사")
        # 원문 쪽에서 하나로 찾았어도 보관 전체에 첨부가 다른 같은 제목 행이 있으면 고르지 않는다.
        with self.assertRaises(ValueError):
            page_media(EVENT_API_URL, event_page(row), title="합성 행사",
                       event_rows=[row, {**row, "IDX": 9, "ATTACH_ID": "FILE_2", "THUMBNAIL": THUMBNAIL + "2"}])


def document(*sources) -> bytes:
    return json.dumps({"data": {
        "notices": [{"event_id": f"e{n}", "title": f"공지{n}", "source_version_ids": [version]}
                    for n, (_, version) in enumerate(sources)],
        "sources": [{"document_version_id": version, "document_id": f"d{version}", "official_url": url,
                     "title": "합성 행사"} for url, version in sources],
    }}).encode()


class CollectTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.root = private_root(temporary)
        self.out = self.enterContext(OutputDir(self.root / "out", self.root))
        self.archive = Path(temporary).resolve() / "event-archive"
        self.archive.mkdir()
        (self.archive / "page-1.json").write_bytes(event_page(
            {"IDX": 7, "TITLE": "합성 행사", "ATTACH_ID": "FILE_1", "THUMBNAIL": THUMBNAIL}))

    def run_collect(self, web, *sources, extra=(), sleep=lambda _: None):
        collect(self.out, document(*sources), event_archive=self.archive, extra_urls=list(extra), fetch=web,
                sleep=sleep)
        return read_manifest(self.out)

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
        self.assertEqual(report["saved_items_by_stage"], {"http": 2})
        self.assertEqual(report["expected"]["0" * 64], [])

    def test_rerun_keeps_rows_of_notices_missing_from_the_new_run_and_earlier_saved_files(self):
        web = FakeWeb({CITY_URL: city_notice(), CITY_FILE: hwpx(b"application/hwp+zip"),
                       GOSI_URL: gosi_detail().encode()})
        first = self.run_collect(web, (CITY_URL, "v1"), (GOSI_URL, "v2"))
        web.responses[CITY_FILE] = SourceHTTPError(503)  # 다시 받을 때 일시 오류
        second = self.run_collect(web, (CITY_URL, "v1"))
        self.assertEqual(len(second), len(first))
        self.assertEqual([row["status"] for row in second], [row["status"] for row in first])
        self.assertEqual(second[1]["status"], "saved")  # 전에 저장한 첨부 줄을 남긴다.
        self.assertTrue((self.root / "out" / "manifest.prev.jsonl").exists())

    def test_one_bad_item_does_not_stop_collection_and_rows_survive_interruption(self):
        city2 = board_detail_url("city", "203044")
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(),
                       CITY_FILE: RuntimeError("저장 중 오류"), city2: KeyboardInterrupt()})
        with self.assertRaises(KeyboardInterrupt):
            self.run_collect(web, (CITY_URL, "v1"), (city2, "v2"))
        rows = read_manifest(self.out)  # 멈추기 전에 끝낸 공지의 줄은 남는다.
        self.assertEqual([(row["event_id"], row["status"]) for row in rows],
                         [("e0", "skipped_robots"), ("e0", "failed")])
        self.assertIn("RuntimeError", rows[1]["reason"])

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
        rows = self.run_collect(web, (CITY_URL, "v1"))
        self.assertEqual((rows[1]["status"], rows[1]["format_by_header"]), ("saved_unverified", "text"))

    def test_invalid_welfare_address_is_recorded_without_stopping(self):
        welfare = "https://www.bokjiro.go.kr/ssis-tbu/twataa/wlfareInfo/moveTWAT52011M.do?wlfareInfoId=WLF00000915"
        archive = self.root.parent.parent / "welfare"
        archive.mkdir()
        (archive / "detail-WLF00000915.xml").write_bytes(detail_xml("WLF00000915", (
            "<basfrmList><wlfareInfoDtlCd>040</wlfareInfoDtlCd><wlfareInfoReldNm>a.hwp</wlfareInfoReldNm>"
            "<wlfareInfoReldCn>https://[www.bokjiro.go.kr/x</wlfareInfoReldCn></basfrmList>")))
        web = FakeWeb({"https://www.anseong.go.kr/robots.txt": ROBOTS, CITY_URL: city_notice(), CITY_FILE: JPEG})
        collect(self.out, document((welfare, "v1"), (CITY_URL, "v2")), event_archive=self.archive,
                welfare_archive=archive, fetch=web, sleep=lambda _: None)
        rows = read_manifest(self.out)
        self.assertEqual([row["status"] for row in rows], ["failed", "skipped_robots", "saved"])


class OutputDirTest(unittest.TestCase):
    def test_output_must_sit_directly_under_private_root_without_symlinks(self):
        with TemporaryDirectory() as temporary:
            root = private_root(temporary)
            for out, base in ((Path(temporary).resolve() / "elsewhere", root), (root / "a" / "b", root),
                              (Path(temporary).resolve() / "x", Path(temporary).resolve())):
                with self.subTest(out=out), self.assertRaises(ValueError):
                    OutputDir(out, base)
            (root / "out").mkdir(mode=0o700)
            os.symlink(Path(temporary).resolve(), root / "out" / "files")
            with self.assertRaises(ValueError):
                OutputDir(root / "out", root)

    def test_store_repairs_partial_file_and_keeps_identical_one(self):
        with TemporaryDirectory() as temporary:
            root = private_root(temporary)
            with OutputDir(root / "out", root) as out:
                name = hashlib.sha256(PNG).hexdigest() + ".png"
                (root / "out" / "files" / name).write_bytes(PNG[:3])  # 중단된 쓰기
                out.store(name, PNG)
                self.assertEqual((root / "out" / "files" / name).read_bytes(), PNG)
                before = os.stat(root / "out" / "files" / name).st_ino
                out.store(name, PNG)
                self.assertEqual(os.stat(root / "out" / "files" / name).st_ino, before)
                self.assertEqual(oct(os.stat(root / "out" / "files" / name).st_mode & 0o777), "0o600")

    def test_manifest_with_unicode_line_separator_round_trips(self):
        with TemporaryDirectory() as temporary:
            root = private_root(temporary)
            with OutputDir(root / "out", root) as out:
                rows = [{"official_url": "u", "status": "saved", "title": "줄 구분 문단"}]
                write_manifest(out, rows)
                self.assertEqual(read_manifest(out), rows)


class CompleteTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(TemporaryDirectory())
        self.root = private_root(temporary)
        self.out = self.enterContext(OutputDir(self.root / "out", self.root))
        self.out.write("robots", "www.anseong.go.kr.txt", ROBOTS)
        self.base = {"event_id": "e", "official_url": CITY_URL, "board": "city", "source_title": "합성 공지",
                     "notice_title": "합성 공지", "document_version_id": "v", "page_status": "fetched"}

    def run_complete(self, rows, browser, web=None):
        write_manifest(self.out, rows)
        result = complete(self.out, browser_factory=lambda: browser, fetch=web or FakeWeb({}), sleep=lambda _: None)
        return read_manifest(self.out), result

    def test_supplements_blocked_refused_script_and_large_files(self):
        image = "https://www.anseong.go.kr/common/imgView.do?attachId=a&fileSn=b&mode=origin"
        refused = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=r&fileSn=s"
        large = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=c&fileSn=d"
        allowed_image = "https://www.anseong.go.kr/edu/common/imgView.do?attachId=e&fileSn=f"
        big_http = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=g&fileSn=h"
        clicked = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=a@b.hwpx&sys_file_nm=x&file_path=/y"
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
        hwp = ole("FileHeader")
        browser = FakeBrowser({
            image: {"raw": PNG, "final_url": image},
            refused: {"raw": hwp, "disposition": 'attachment; filename="a.hwp"', "final_url": refused},
            large: [ValueError("브라우저 응답이 허용 크기를 초과했습니다."), {"raw": b"%PDF-1.7 big", "final_url": large}],
            (CITY_URL, "스크립트.hwpx"): clicked,
        })
        web = FakeWeb({allowed_image: JPEG, big_http: b"%PDF-1.7 scanned", clicked: hwpx(b"application/hwp+zip")})
        updated, result = self.run_complete(rows, browser, web)

        self.assertEqual([(row["status"], row["fetch_method"], row["robots"], row.get("size_limit")) for row in updated], [
            ("saved", "browser", "disallowed", SMALL), ("saved", "browser", "allowed", SMALL),
            ("saved", "browser", "allowed", LARGE), ("saved", "http", "allowed", SMALL),
            ("failed", "http", "allowed", None), ("saved", "browser_click", "unavailable", SMALL),
            ("no_attachments", None, None, None), ("saved", "http", "allowed", LARGE)])
        self.assertEqual(browser.calls, [
            ("download", image, SMALL), ("download", refused, SMALL), ("download", large, SMALL),
            ("download", large, LARGE), ("click", CITY_URL, "스크립트.hwpx")])
        self.assertEqual(web.calls, [allowed_image, clicked, big_http])
        self.assertEqual(web.limits, [SMALL, SMALL, LARGE])
        self.assertEqual(browser.closed, 1)
        self.assertEqual((updated[1]["server_filename"], updated[1]["format_by_header"], updated[1]["format_match"]),
                         ("a.hwp", "hwp", True))
        self.assertEqual((updated[5]["final_url"], updated[5]["format_by_header"]), (clicked, "hwpx"))
        self.assertEqual(result["by_stage_status"], {
            "browser:saved": 2, "browser:too_large": 1, "browser_large:saved": 1, "http:saved": 1,
            "browser_click:saved": 1, "http_large:saved": 1})

    def test_legacy_robots_blocked_image_goes_to_the_browser(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_image"}]
        browser = FakeBrowser({CITY_IMAGE: {"raw": PNG, "final_url": CITY_IMAGE}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual((updated[0]["status"], updated[0]["fetch_method"]), ("saved", "browser"))

    def test_response_from_another_address_is_not_stored(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_robots"}]
        other = CITY_IMAGE.replace("mode=origin", "mode=ratio")  # 질의만 다른 앞 화면의 응답
        browser = FakeBrowser({CITY_IMAGE: {"raw": PNG, "final_url": other}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual((updated[0]["status"], updated[0]["file"]), ("rejected_host", None))
        self.assertEqual(list((self.root / "out" / "files").iterdir()), [])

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
        self.assertEqual((report["mismatches"], report["mismatches_personal"]), ([], 1))
        self.assertEqual((report["failures"], report["failures_personal"]), ([], 1))
        self.assertNotIn("체납", json.dumps(report, ensure_ascii=False))

    def test_transient_browser_failure_is_retried_on_the_next_run_up_to_the_limit(self):
        rows = [{**self.base, "attachment_index": 1, "kind": "image", "label": None, "source_url": CITY_IMAGE,
                 "status": "skipped_robots"}]
        error = BrowserError("브라우저 오류: WebDriverException")
        browser = FakeBrowser({CITY_IMAGE: [error, {"raw": PNG, "final_url": CITY_IMAGE}]})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual((updated[0]["status"], updated[0]["retryable"], updated[0]["attempts"]), ("failed", True, 2))
        updated, _ = self.run_complete(updated, browser)
        self.assertEqual((updated[0]["status"], updated[0]["attempts"]), ("saved", 3))
        exhausted = {**updated[0], "status": "failed", "retryable": True, "attempts": attachments.MAX_ATTEMPTS}
        _, result = self.run_complete([exhausted], FakeBrowser({}))
        self.assertEqual(result["requested"], 0)

    def test_old_browser_rows_with_shared_hash_or_other_address_are_fetched_again(self):
        second = CITY_IMAGE.replace(ATTACH_ID, "f" * 64)
        third = CITY_IMAGE.replace(ATTACH_ID, "e" * 64)
        digest = hashlib.sha256(PNG).hexdigest()
        self.out.store(f"{digest}.png", PNG)
        old = {**self.base, "kind": "image", "label": None, "status": "saved", "fetch_method": "browser",
               "size_limit": SMALL, "file": f"files/{digest}.png", "sha256": digest, "bytes": len(PNG),
               "format_by_header": "png"}
        rows = [{**old, "attachment_index": 1, "source_url": CITY_IMAGE, "final_url": CITY_IMAGE},
                {**old, "attachment_index": 2, "source_url": second, "final_url": second},
                {**old, "attachment_index": 3, "source_url": third, "final_url": third, "sha256": "x",
                 "file": None}]
        browser = FakeBrowser({CITY_IMAGE: {"raw": PNG, "final_url": CITY_IMAGE},
                               second: [BrowserError("브라우저 오류: TimeoutException")],
                               third: {"raw": JPEG, "final_url": third}})
        updated, _ = self.run_complete(rows, browser)
        self.assertEqual([call[1] for call in browser.calls], [CITY_IMAGE, second, third])
        self.assertEqual((updated[0]["status"], updated[0]["fetch_version"]), ("saved", attachments.FETCH_VERSION))
        # 다시 확인하다 일시 오류가 나면 기존 저장 줄을 두고 다음 실행에서 다시 확인한다.
        self.assertEqual((updated[1]["status"], updated[1].get("fetch_version")), ("saved", None))
        self.assertIn("recheck_error", updated[1])
        self.assertEqual(updated[2]["format_by_header"], "jpeg")  # 파일이 없거나 해시가 다르면 다시 받는다.


class ChromeDownloaderTest(unittest.TestCase):
    def test_downloads_are_denied_and_attachments_are_fetched_from_a_script_free_context(self):
        driver = FakeDriver([fetched(CITY_IMAGE, PNG), fetched(CITY_FILE, JPEG)])
        browser = chrome(driver)
        self.assertIn(("Browser.setDownloadBehavior", {"behavior": "deny"}), driver.cdp)
        got = browser.download(CITY_IMAGE, SMALL)
        self.assertEqual((got["raw"], got["final_url"]), (PNG, CITY_IMAGE))
        browser.download(CITY_FILE, SMALL)
        # 첨부 주소로 화면을 이동하지 않고, 같은 출처 robots.txt 문서는 한 번만 연다.
        self.assertEqual(driver.gets, ["about:blank", "https://www.anseong.go.kr/robots.txt"])
        self.assertEqual([args for _, args in driver.async_calls], [(CITY_IMAGE, SMALL), (CITY_FILE, SMALL)])

    def test_response_for_another_address_is_rejected(self):
        stale = CITY_IMAGE.replace("mode=origin", "mode=ratio")
        browser = chrome(FakeDriver([fetched(stale, PNG)]))
        with self.assertRaises(RejectedHost):
            browser.download(CITY_IMAGE, SMALL)

    def test_size_limit_status_and_driver_errors(self):
        browser = chrome(FakeDriver([{"status": 200, "url": CITY_IMAGE, "too_large": SMALL + 1},
                                     {"status": 404, "url": CITY_IMAGE, "body": ""}, DriverError("boom"),
                                     {"error": "TypeError: Failed to fetch"}]))
        with self.assertRaisesRegex(ValueError, "허용 크기를 초과"):
            browser.download(CITY_IMAGE, SMALL)
        with self.assertRaisesRegex(ValueError, "HTTP 404"):
            browser.download(CITY_IMAGE, SMALL)
        for _ in range(2):
            with self.assertRaises(BrowserError):
                browser.download(CITY_IMAGE, SMALL)

    def test_context_must_be_plain_text_of_the_same_origin(self):
        with self.assertRaisesRegex(ValueError, "스크립트 없는"):
            chrome(FakeDriver(content_type="text/html")).download(CITY_IMAGE, SMALL)
        eminwon = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=a"
        failing = FakeDriver(fail_get={"https://eminwon.anseong.go.kr/robots.txt"})
        with self.assertRaises(ValueError) as caught:
            chrome(failing).download(eminwon, SMALL)
        self.assertNotIsInstance(caught.exception, BrowserError)  # 리디렉션은 다시 해도 같으므로 일시 오류가 아니다.
        with self.assertRaises(ValueError):
            chrome(FakeDriver()).download("https://www.anseong.go.kr:8443/x", SMALL)

    def test_click_captures_go_download_arguments_without_navigating(self):
        source = ('function goDownload(a, b, c) { var url = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp'
                  '?user_file_nm="+encodeURI(a)+"&sys_file_nm="+encodeURI(b)+"&file_path="+encodeURI(c); }')
        call = ["모집 공고.hwpx", "모집 공고_ofr_qU@ADe_1.hwpx", "/ntishome/file/upload/ofr/ofr/20261117"]
        driver = FakeDriver([{"source": source, "calls": [call]}])
        url = chrome(driver).click(GOSI_URL, "모집 공고.hwpx")
        self.assertEqual(url, "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm="
                              "%EB%AA%A8%EC%A7%91%20%EA%B3%B5%EA%B3%A0.hwpx&sys_file_nm=%EB%AA%A8%EC%A7%91%20"
                              "%EA%B3%B5%EA%B3%A0_ofr_qU@ADe_1.hwpx&file_path=/ntishome/file/upload/ofr/ofr/20261117")
        self.assertEqual(driver.gets, ["about:blank", GOSI_URL, "about:blank"])
        for calls in ([], [call, call]):
            with self.subTest(calls=len(calls)), self.assertRaises(ValueError):
                click_url(source, calls)
        with self.assertRaises(ValueError):
            click_url(source.replace("encodeURI(c)", "c"), [call])
        moved = FakeDriver(redirects={GOSI_URL: "https://www.anseong.go.kr/login.do"})
        with self.assertRaises(RejectedHost):
            chrome(moved).click(GOSI_URL, "모집 공고.hwpx")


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

        with patch.object(attachments.socket, "getaddrinfo", answers("203.0.113.9", "198.51.100.7")):
            with self.assertRaises(RejectedHost):  # 문서용 예약 대역도 공인 주소가 아니다.
                public_address("www.anseong.go.kr")
        for addresses in (("127.0.0.1",), ("10.0.0.5",), ("8.8.8.8", "192.168.0.1"), ("::1",), ("169.254.1.1",)):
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
        arguments = browser_arguments({"a.example": "8.8.8.8", "b.example": "2001:4860:4860::8888"})
        self.assertIn("--host-resolver-rules=MAP a.example 8.8.8.8, MAP b.example [2001:4860:4860::8888], "
                      "MAP * ~NOTFOUND", arguments)
        self.assertIn("--proxy-bypass-list=https://a.example:443;https://b.example:443;<-loopback>", arguments)
        self.assertIn("--proxy-server=http://127.0.0.1:1", arguments)
        self.assertEqual(attachments._WEBRTC_PREFS["webrtc.ip_handling_policy"], "disable_non_proxied_udp")


if __name__ == "__main__":
    unittest.main()
