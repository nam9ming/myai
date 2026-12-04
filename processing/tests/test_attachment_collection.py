from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZIP_DEFLATED, ZipFile

from processing.collection import attachments
from processing.collection.attachments import (
    RejectedHost, _check_shown, browser_arguments, checked_url, collect, complete, detect_format, disposition_name,
    name_format, page_media, read_manifest, summarize, zip_entries,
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
GOSI_URL = gosi_detail_url("75365")
EVENT_API_URL = "https://www.anseong.go.kr/api/v1/event/program/list.do?currentPage=1"
THUMBNAIL = "https://www.anseong.go.kr/api/v1/event/image/view.do?attachId=FILE_1"


def package(entries: dict[str, bytes]) -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w", ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return stream.getvalue()


def event_page(*rows) -> bytes:
    return json.dumps({"success": True, "list": list(rows)}, ensure_ascii=False).encode()


class FormatTest(unittest.TestCase):
    def test_detects_header_and_container_marks(self):
        cases = {
            b"%PDF-1.7 synthetic": "pdf",
            OLE + b"\x00" * 600 + b"HWP Document File": "hwp",
            OLE + b"\x00" * 600 + "WordDocument".encode("utf-16-le"): "doc",
            OLE + b"\x00" * 600: "ole",
            hwpx(b"application/hwp+zip"): "hwpx",
            hwpx(b"application/zip"): "zip",
            package({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"<w/>"}): "docx",
            package({"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<x/>"}): "xlsx",
            package({"a.txt": b"synthetic"}): "zip",
            b"PK\x03\x04broken": "zip_broken",
            PNG: "png",
            b"\xff\xd8\xff\xe0synthetic": "jpeg",
            b"GIF89a synthetic": "gif",
            b"\n<!DOCTYPE html><html><body>error</body></html>": "html",
            b"": "empty",
            b"synthetic bytes": "unknown",
        }
        for raw, expected in cases.items():
            with self.subTest(expected=expected, head=raw[:12]):
                self.assertEqual(detect_format(raw), expected)

    def test_zip_entries_lists_names_without_extracting(self):
        utf8 = package({"보훈수당 신청서식.hwp": b"synthetic", "b.txt": b"x"})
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
        _, items, _ = page_media(EVENT_API_URL, event_page(), title="합성 행사", event_rows=[row])
        self.assertEqual(items, [{"kind": "attachment", "source_url": THUMBNAIL, "label": None}])
        _, items, _ = page_media(EVENT_API_URL, event_page({**row, "ATTACH_ID": None}), title="합성 행사")
        self.assertEqual(items, [])
        # 같은 제목의 반복 행사는 첨부가 모두 같으면 받고, 다르면 고르지 않는다.
        _, items, _ = page_media(EVENT_API_URL, event_page(row, {**row, "IDX": 8}), title="합성 행사")
        self.assertEqual(items, [{"kind": "attachment", "source_url": THUMBNAIL, "label": None}])
        with self.assertRaises(ValueError):
            page_media(EVENT_API_URL, event_page(row, {**row, "IDX": 8, "ATTACH_ID": None}), title="합성 행사")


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
        if isinstance(response, Exception):
            raise response
        return response


class CollectTest(unittest.TestCase):
    def test_collects_each_page_and_file_once_with_manifest(self):
        gosi = gosi_detail()
        gosi_file = parse_gosi_attachments(gosi, notice_id="75365")[0]["source_url"]
        road = "https://www.anseong.go.kr/depart/roadConstruction/view.do?idx=1&mId=0901020300&state=2"
        extra = gosi_detail_url("75366")
        extra_html = gosi_detail("75366", files=(("큰파일.pdf", "큰파일_1.pdf", "/up"),))
        extra_file = parse_gosi_attachments(extra_html, notice_id="75366")[0]["source_url"]
        same_bytes = hwpx(b"application/hwp+zip")
        web = FakeWeb({
            "https://www.anseong.go.kr/robots.txt": b"User-agent: *\nDisallow: /common/\n",
            CITY_URL: city_notice(),
            CITY_FILE: [ValueError("www.anseong.go.kr 응답을 받지 못했습니다."),
                        (same_bytes, {"content-disposition": 'attachment; filename="a.hwpx"'})],
            GOSI_URL: gosi.encode(),
            gosi_file: same_bytes,
            extra: extra_html.encode(),
            extra_file: (ValueError("eminwon.anseong.go.kr 응답이 허용 크기를 초과했습니다."),
                         {"content-length": "99999999"}),
            THUMBNAIL: b"<html><body>error</body></html>",
            road: b'<a href="https://evil.example\\@www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=x">x.pdf</a>',
        })
        sources = [(CITY_URL, "v1"), (CITY_URL, "v2"), (GOSI_URL, "v3"), ("https://www.utic.go.kr/guide/x.do", "v4"),
                   (road, "v5"), (EVENT_API_URL, "v6")]
        document = {"data": {
            "notices": [{"event_id": f"e{n}", "title": f"공지{n}", "source_version_ids": [version]}
                        for n, (_, version) in enumerate(sources)],
            "sources": [{"document_version_id": version, "document_id": f"d{version}", "official_url": url,
                         "title": "합성 행사"} for url, version in sources],
        }}
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "event-archive"
            archive.mkdir()
            (archive / "page-1.json").write_bytes(event_page(
                {"IDX": 7, "TITLE": "합성 행사", "ATTACH_ID": "FILE_1", "THUMBNAIL": THUMBNAIL}))
            out = root / "out"
            summary = collect(out, json.dumps(document).encode(), event_archive=archive, extra_urls=[extra],
                              fetch=web, sleep=lambda _: None)
            rows = [json.loads(line) for line in (out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()]
            files = sorted(path.name for path in (out / "files").iterdir())
            report = summarize(rows, [attachments.hashlib.sha256(same_bytes).hexdigest(), "0" * 64])

        self.assertEqual(web.calls.count(CITY_URL), 1)
        self.assertEqual(web.calls.count(CITY_FILE), 2)  # 연결 실패 뒤 한 번 다시 요청
        statuses = [(row["event_id"], row["attachment_index"], row.get("kind"), row["status"]) for row in rows]
        self.assertEqual(statuses, [
            ("e0", 1, "image", "skipped_robots"), ("e0", 2, "attachment", "saved"),
            ("e1", 1, "image", "skipped_robots"), ("e1", 2, "attachment", "saved"),
            ("e2", 1, "attachment", "saved"),
            ("e3", None, None, "page_skipped_host"),
            ("e4", 1, "attachment", "rejected_url"),
            ("e5", 1, "attachment", "failed"),
            (None, 1, "attachment", "too_large"),
        ])
        saved = [row for row in rows if row["status"] == "saved"]
        self.assertEqual({row["file"] for row in saved}, {f"files/{saved[0]['sha256']}.hwpx"})
        self.assertEqual(files, [f"{saved[0]['sha256']}.hwpx"])
        self.assertEqual(saved[0]["server_filename"], "a.hwpx")
        self.assertTrue(all(row["format_match"] for row in saved))
        self.assertEqual(rows[-1]["bytes"], 99999999)
        self.assertEqual(rows[-2]["format_by_header"], "html")
        self.assertEqual(rows[4]["parser"], "gosi")
        self.assertEqual(summary["status"]["saved"], 3)
        self.assertEqual(report["saved_files"], 1)
        self.assertEqual(report["formats"]["hwpx"]["files"], 1)
        self.assertEqual(report["expected"]["0" * 64], [])
        self.assertEqual(len(next(value for key, value in report["expected"].items() if key != "0" * 64)), 1)
        self.assertEqual([(row["robots"], row["fetch_method"]) for row in rows[:5]], [
            ("disallowed", None), ("allowed", "http"), ("disallowed", None), ("allowed", "http"),
            ("unavailable", "http")])  # eminwon robots.txt를 받지 못하면 규칙 없이 받는다.
        self.assertFalse(any(row["personal_data_suspected"] for row in rows))
        self.assertEqual(report["saved_items_by_stage"], {"http": 2})
        self.assertEqual(sum(report["unresolved_by_reason"].values()), 4)  # 막힌 이미지·HTML 응답·크기 초과·거부 주소
        self.assertFalse(any("evil" in call for call in web.calls))


class FakeBrowser:
    def __init__(self, responses: dict):
        self.responses = responses
        self.calls: list[tuple] = []
        self.closed = False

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

    def click(self, page_url, label, limit):
        self.calls.append(("click", page_url, label, limit))
        return self._answer((page_url, label))

    def quit(self):
        self.closed = True


class CompleteTest(unittest.TestCase):
    def test_supplements_blocked_refused_script_and_large_files(self):
        image = "https://www.anseong.go.kr/common/imgView.do?attachId=a&fileSn=b&mode=origin"
        refused = "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?user_file_nm=a.hwp"
        large = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=c&fileSn=d"
        allowed_image = "https://www.anseong.go.kr/edu/common/imgView.do?attachId=e&fileSn=f"
        big_http = "https://www.anseong.go.kr/cmm/fms/FileDown.do?atchFileId=g&fileSn=h"
        hwp = OLE + b"\x00" * 600 + b"HWP Document File"
        base = {"event_id": "e", "official_url": CITY_URL, "board": "city", "source_title": "합성 공지",
                "notice_title": "합성 공지", "document_version_id": "v", "page_status": "fetched"}
        rows = [
            {**base, "attachment_index": 1, "kind": "image", "label": None, "source_url": image,
             "status": "skipped_robots"},
            # fetch_method·size_limit이 없는 이전 기록의 403 실패
            {**base, "attachment_index": 2, "kind": "attachment", "label": "공시송달 명단.hwp", "source_url": refused,
             "status": "failed", "reason": "HTTP 403", "format_by_header": None},
            {**base, "attachment_index": 3, "kind": "attachment", "label": "큰.pdf", "source_url": large,
             "status": "failed", "reason": None, "fetch_method": "http", "format_by_header": "html"},
            {**base, "attachment_index": 4, "kind": "image", "label": None, "source_url": allowed_image,
             "status": "skipped_image"},
            {**base, "attachment_index": 5, "kind": "attachment", "label": "없음.pdf", "source_url": large,
             "status": "failed", "reason": "HTTP 404", "fetch_method": "http", "format_by_header": None},
            {**base, "attachment_index": 6, "kind": "attachment", "label": "스크립트.hwpx", "source_url": None,
             "status": "no_url"},
            {**base, "attachment_index": None, "status": "no_attachments"},
            {**base, "attachment_index": 7, "kind": "attachment", "label": "스캔.pdf", "source_url": big_http,
             "status": "too_large", "reason": "응답이 허용 크기를 초과했습니다.", "format_by_header": None},
        ]
        browser = FakeBrowser({
            image: {"raw": PNG, "final_url": image},
            refused: {"raw": hwp, "disposition": 'attachment; filename="a.hwp"', "final_url": refused},
            large: [ValueError("브라우저 내려받기가 허용 크기를 초과했습니다."), {"raw": b"%PDF-1.7 big", "final_url": large}],
            (CITY_URL, "스크립트.hwpx"): {"raw": hwpx(b"application/hwp+zip"), "filename": "스크립트.hwpx",
                                         "final_url": "https://eminwon.anseong.go.kr/emwp/jsp/ofr/FileDown.jsp?x"},
        })
        web = FakeWeb({allowed_image: b"\xff\xd8\xff\xe0synthetic", big_http: b"%PDF-1.7 scanned"})
        opened = []
        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            (out / "files").mkdir()
            (out / "robots").mkdir()
            (out / "robots" / "www.anseong.go.kr.txt").write_bytes(b"User-agent: *\nDisallow: /common/\n")
            (out / "manifest.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            result = complete(out, browser_factory=lambda directory: opened.append(directory) or browser,
                              fetch=web, sleep=lambda _: None)
            updated = read_manifest(out)
            self.assertEqual([json.loads(line) for line in (out / "manifest-http.jsonl").read_text().splitlines()], rows)
            self.assertEqual(opened, [out / "browser-downloads"])

        large_limit, small = attachments.LARGE_MAX_BYTES, attachments.MAX_BYTES
        self.assertEqual([(row["status"], row["fetch_method"], row["robots"], row.get("size_limit")) for row in updated], [
            ("saved", "browser", "disallowed", small), ("saved", "browser", "unavailable", small),
            ("saved", "browser", "allowed", large_limit), ("saved", "http", "allowed", small),
            ("failed", "http", "allowed", None), ("saved", "browser_click", None, small),
            ("no_attachments", None, None, None), ("saved", "http", "allowed", large_limit)])
        self.assertEqual(browser.calls, [
            ("download", image, small), ("download", refused, small), ("download", large, small),
            ("download", large, large_limit), ("click", CITY_URL, "스크립트.hwpx", small)])
        self.assertTrue(browser.closed)
        self.assertEqual(web.calls, [allowed_image, big_http])
        self.assertEqual(web.limits, [small, large_limit])
        self.assertEqual((updated[1]["server_filename"], updated[1]["format_by_header"], updated[1]["format_match"]),
                         ("a.hwp", "hwp", True))
        self.assertEqual(updated[5]["format_by_header"], "hwpx")
        self.assertEqual([row["personal_data_suspected"] for row in updated],
                         [False, True, False, False, False, False, False, False])
        self.assertEqual(result["by_stage_status"], {
            "browser:saved": 2, "browser:too_large": 1, "browser_large:saved": 1, "http:saved": 1,
            "browser_click:saved": 1, "http_large:saved": 1})


class BrowserSafetyTest(unittest.TestCase):
    def test_checked_url_rejects_ambiguous_forms_and_rebuilds(self):
        hosts = frozenset({"www.anseong.go.kr"})
        self.assertEqual(checked_url("https://www.anseong.go.kr/cmm/fms/FileDown.do?a=1#frag", hosts),
                         "https://www.anseong.go.kr/cmm/fms/FileDown.do?a=1")
        for url in ("https://evil.example\\@www.anseong.go.kr/x", "https://www.anseong.go.kr\\@evil.example/x",
                    "https://user:pass@www.anseong.go.kr/x", "https://@www.anseong.go.kr/x",
                    "https://www.anseong.go.kr:8443/x", "http://www.anseong.go.kr/x", "https://evil.example/x",
                    "https://www.anseong.go.kr/a b", "https://www.anseong.go.kr/\tx", "https://www.anseong.go.kr/\x00",
                    "https://WWW.anseong.go.kr/x", "https://www.anseong.go.kr/한글", "file:///etc/hosts", None):
            with self.subTest(url=url), self.assertRaises(ValueError):
                checked_url(url, hosts)

    def test_browser_blocks_other_hosts_and_checks_shown_address(self):
        arguments = browser_arguments(frozenset({"a.example", "b.example"}))
        self.assertIn("--host-rules=MAP * ~NOTFOUND, EXCLUDE a.example, EXCLUDE b.example", arguments)
        self.assertIn("--proxy-bypass-list=a.example;b.example;<-loopback>", arguments)
        hosts = frozenset({"www.anseong.go.kr"})
        _check_shown("https://www.anseong.go.kr/x", hosts)
        _check_shown("data:,", hosts, allow_blank=True)
        for shown in ("https://evil.example/x", "file:///etc/hosts", "data:text/html,x", "http://www.anseong.go.kr/",
                      "data:,"):
            with self.subTest(shown=shown), self.assertRaises(RejectedHost):
                _check_shown(shown, hosts)

    def test_redirected_or_unverified_browser_files_are_discarded_and_rechecked(self):
        moved = "https://www.anseong.go.kr/common/imgView.do?attachId=m&fileSn=n&mode=origin"
        refused = "https://www.anseong.go.kr/common/imgView.do?attachId=r&fileSn=s&mode=origin"
        old = "https://www.anseong.go.kr/common/imgView.do?attachId=o&fileSn=p&mode=origin"
        base = {"event_id": "e", "official_url": CITY_URL, "board": "city", "source_title": "합성",
                "notice_title": "합성", "document_version_id": "v", "page_status": "fetched", "kind": "image",
                "label": None}
        rows = [
            {**base, "attachment_index": 1, "source_url": moved, "status": "skipped_robots"},
            {**base, "attachment_index": 2, "source_url": refused, "status": "skipped_robots"},
            # 출처를 확인하지 않던 버전으로 받은 기록은 다시 받아 확인한다.
            {**base, "attachment_index": 3, "source_url": old, "status": "saved", "fetch_method": "browser",
             "size_limit": attachments.MAX_BYTES, "file": "files/old.png", "sha256": "old"},
        ]
        browser = FakeBrowser({
            moved: {"raw": PNG, "final_url": "https://evil.example/poster.png"},
            refused: RejectedHost("브라우저가 허용 밖 주소로 이동했습니다(https://evil.example)."),
            old: {"raw": b"\xff\xd8\xff\xe0checked", "final_url": old},
        })
        with TemporaryDirectory() as temporary:
            out = Path(temporary)
            (out / "files").mkdir()
            (out / "files" / "old.png").write_bytes(PNG)
            (out / "manifest.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            result = complete(out, browser_factory=lambda _: browser, fetch=FakeWeb({}), sleep=lambda _: None)
            updated = read_manifest(out)
            files = sorted(path.name for path in (out / "files").iterdir())

        self.assertEqual([(row["status"], row["file"], row["final_url"]) for row in updated], [
            ("rejected_host", None, None), ("rejected_host", None, None),
            ("saved", f"files/{updated[2]['sha256']}.jpeg", old)])
        # 허용 밖 출처 파일은 저장하지 않고, 다른 작업이 읽는 중일 수 있는 기존 파일은 지우지 않는다.
        self.assertEqual(files, sorted([f"{updated[2]['sha256']}.jpeg", "old.png"]))
        self.assertEqual(result["by_stage_status"], {"browser:rejected_host": 2, "browser:saved": 1})


if __name__ == "__main__":
    unittest.main()
