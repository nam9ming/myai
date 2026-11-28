import gzip
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import MagicMock, patch

from processing.collection import official_web
from processing.collection.robots import MAX_BYTES, NO_RULES, fetch_rules, robots_rules, robots_text, verify_rules

SOURCE = "시험 robots.txt"
OPTIONS = {"url": "https://robots.invalid/robots.txt", "source": SOURCE,
           "check_url": "https://robots.invalid/index.do?menu_id=0008"}
# 2026-11-29 실제 체육시설 robots.txt 응답(HTTP 400, text/html 166바이트, CRLF)과 같은 꼴의 합성 본문이다.
BLOCKED = (b'<!DOCTYPE HTML PUBLIC "-//IETF//DTD HTML 2.0//EN">\r\n<HTML><HEAD>\r\n<TITLE>400 Bad Request</TITLE>\r\n'
           b'</HEAD><BODY>\r\n<H1>Request Blocked</H1>\r\n</BODY></HTML>\r\n<br><br><br>')
RAW_KEYS = {"source_url", "file", "sha256", "fetched_at", "status"}


def served(status=200, body=b"", headers=None, **options):
    """네트워크 없이 official_web._fetch가 받을 응답을 꾸민다."""
    response = MagicMock(status=status)
    response.__enter__.return_value = response
    response.__exit__.return_value = False
    response.getheader.side_effect = (headers or {}).get
    response.read.side_effect = lambda size: body[:size]
    connection = MagicMock()
    connection.getresponse.return_value = response
    return patch.object(official_web, "HTTPSConnection", **(options or {"return_value": connection}))


def unknown_error():
    raise ValueError("x")


def real_fetch():
    return official_web._fetch("GET", "/robots.txt", None, MAX_BYTES, host="robots.invalid", source=SOURCE)


class RobotsPolicyTest(unittest.TestCase):

    def test_long_whitespace_line_is_classified_in_linear_time(self):
        # 키 앞 공백을 정규식으로 맞추던 판별은 이 줄에서 수 분이 걸렸다(ReDoS).
        started = time.perf_counter()
        self.assertFalse(robots_text(b"\x0b" * 200_000 + b"x"))
        self.assertTrue(robots_text(b"\x0b" * 200_000 + b"Disallow: /"))
        self.assertLess(time.perf_counter() - started, 2)
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()

    def run_policy(self, fetch):
        """새 디렉터리에 받아 기록하고, 재검증이 같은 규칙을 다시 내는지 확인한다."""
        path = self.root / str(len(os.listdir(self.root)))
        path.mkdir(mode=0o700)
        directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, directory)
        entry, rules = fetch_rules(directory, fetch, **OPTIONS)
        self.assertEqual(verify_rules(directory, entry, **OPTIONS), rules)
        return entry, rules, directory, path

    def test_http_errors_and_dropped_connections_proceed_without_rules(self):
        for status in (301, 400, 403, 404, 429, 500, 503):  # 리디렉션은 따르지 않는다.
            with self.subTest(status=status), served(status, BLOCKED):
                entry, rules, _, path = self.run_policy(real_fetch)
                self.assertEqual(entry, {"source_url": OPTIONS["url"], "status": "unavailable",
                                         "error": f"{SOURCE} HTTP 응답 오류({status}).", "http_status": status})
                self.assertEqual((rules, os.listdir(path)), (NO_RULES, []))
        for fault, suffix in (
            ({"side_effect": TimeoutError}, "응답의 대기 시간을 초과했습니다."),
            ({"side_effect": OSError}, "응답을 받지 못했습니다."),
            ({"headers": {"Content-Length": "99"}, "body": b"User-agent: *\n"}, "응답이 전송 중 중단되었습니다."),
        ):
            with self.subTest(suffix=suffix), served(**fault):
                entry, rules, _, _ = self.run_policy(real_fetch)
                self.assertEqual(entry, {"source_url": OPTIONS["url"], "status": "unavailable", "error": f"{SOURCE} {suffix}"})
                self.assertEqual(rules, NO_RULES)

    def test_returned_but_unreadable_responses_stop(self):
        # HTTP 200으로 원문을 돌려줬으나 읽지 못한 응답은 원문을 안 돌려준 상황이 아니라 멈춘다.
        denied = b"User-agent: *\nDisallow: /\n"
        for response, suffix in (
            ({"headers": {"Content-Length": str(MAX_BYTES + 1)}}, "응답이 허용 크기를 초과했습니다."),
            ({"body": denied + b"#" * MAX_BYTES}, "응답이 허용 크기를 초과했습니다."),
            ({"headers": {"Content-Encoding": "gzip"}}, "응답의 인코딩을 지원하지 않습니다."),
            ({"headers": {"Transfer-Encoding": "gzip"}}, "응답의 전송 형식을 확인할 수 없습니다."),
            ({"headers": {"Content-Length": "x"}}, "응답의 길이가 유효하지 않습니다."),
        ):
            with self.subTest(suffix=suffix), served(200, **{"body": denied, **response}):
                entry, rules, _, path = self.run_policy(real_fetch)
                self.assertEqual(entry, {"source_url": OPTIONS["url"], "status": "fetch_failed", "error": f"{SOURCE} {suffix}"})
                self.assertEqual((rules, os.listdir(path)), (None, []))

    def test_bodies_that_are_not_robots_text_proceed_without_rules(self):
        for body in (BLOCKED, "점검 중".encode("cp949") + b"\n",
                     b"Error: Request Blocked\n", b"", b"# comment only\n"):
            with self.subTest(body=body), served(200, body):
                entry, rules, _, path = self.run_policy(real_fetch)
                self.assertEqual((set(entry), entry["status"], rules), (RAW_KEYS, "not_robots", NO_RULES))
                self.assertEqual(((path / "robots.txt").read_bytes(), entry["sha256"]), (body, hashlib.sha256(body).hexdigest()))
                self.assertFalse(robots_text(body))

    def test_malformed_rule_bodies_stop_instead_of_proceeding(self):
        # 규칙 줄이 모두 흔치 않은 꼴이어도 원문으로 보고 멈춘다(Disallow를 버리고 진행하지 않는다).
        rules = "User-agent: *\nDisallow: /\n"
        for body in (rules.encode("utf-16"), rules.encode("utf-16-be"), rules.encode("utf-32"),
                     b"User-agent *\nDisallow /\n", b"User-agent\t*\nDisallow\t/\n",
                     b"User agent: *\nDisalow: /\n", b"Useragent: *\nDiasllow: /\n",
                     b"User-agents: *\nDisallowed: /\n", "User-agent\u200b: *\nDisallow\u2060: /\n".encode(),
                     "User-agent\uff1a *\nDisallow\uff1a /\n".encode(), gzip.compress(rules.encode())):
            with self.subTest(body=body[:40]):
                self.assertTrue(robots_text(body))
                entry, rules_found, _, _ = self.run_policy(lambda: body)
                self.assertEqual((entry["status"], rules_found), ("parse_failed", None))
        # 규칙 꼴이 아닌 안내 글은 그대로 진행한다.
        for body in (b"Allowed hosts only. Contact admin\n", b"Access Denied\n"):
            with self.subTest(body=body):
                self.assertFalse(robots_text(body))

    def test_many_user_agent_lines_are_grouped_in_linear_time(self):
        body = (b"User-agent: a\n" + b"Crawl-delay: 1\nUser-agent: b\n" * 18000 + b"Disallow: /\n")
        started = time.perf_counter()
        robots_rules(body)
        self.assertLess(time.perf_counter() - started, 2)

    def test_real_robots_text_is_applied_and_fails_closed(self):
        for body, status in ((b"User-agent: *\nCrawl-delay: 3\nDisallow: /admin/\n", "allowed"),
                             (b"User-agent: *\nDisallow: /\n", "disallowed"),
                             (b"\xef\xbb\xbfUSER-AGENT: yeogi-it\r\nDisallow: /index.do\r\n", "disallowed"),
                             # 주석·경로의 HTML 글자는 원문 규칙을 버릴 이유가 아니다.
                             (b"User-agent: *\nDisallow: /\n# <html", "disallowed"),
                             (b"User-agent: *\nDisallow: /<!doctype\n", "allowed")):
            with self.subTest(body=body):
                entry, rules, _, _ = self.run_policy(lambda: body)
                self.assertEqual((set(entry), entry["status"]), (RAW_KEYS, status))
                self.assertEqual(rules, robots_rules(body) if status == "allowed" else None)
        unruled = "robots.txt에 규칙이 아닌 줄이 있어 허용 여부를 확정할 수 없습니다."
        for body, error in ((b"User-agent: *\nDisalow: /\n", "robots.txt에 확정할 수 없는 Allow·Disallow 줄이 있습니다."),
                            (b"Disallow: /\n", "robots.txt에 User-agent 줄이 없어 허용 여부를 확정할 수 없습니다."),
                            ("User-agent: *\nDisallow: /index\u3000\n".encode(), unruled),
                            ("Disallow: /index\u3000\n".encode(), unruled),  # 키만 맞아도 원문으로 보고 멈춘다.
                            # SP·HTAB 밖의 공백·BOM·줄바꿈 옆 키도 원문이다.
                            (b"\x0bUser-agent: *\n\x0bDisallow: /\n", unruled),
                            ("\u00a0User-agent: *\n\u00a0Disallow: /\n".encode(), unruled),
                            ("# x\n\ufeffUser-agent: *\n\ufeffDisallow: /\n".encode(), unruled),
                            (b"User-agent\x0c: *\nDisallow\x0c: /\n", unruled),
                            (b"Blocked\x0cUser-agent: *\x0cDisallow: /\n", unruled),
                            # 규칙 줄과 HTML 줄이 섞이면 원문으로 보고 멈춘다.
                            (b"User-agent: *\nDisallow: /\n<Html>", unruled),
                            (b"# x\n<!doctype html>\nDisallow: /\n", unruled),
                            # `<`로 시작해도 뒤에 기록 줄이 있으면 원문으로 보고 멈춘다.
                            (b"<!-- x -->\nUser-agent: *\nDisallow: /\n", unruled),
                            # 키 앞에 다른 글자가 붙어도 원문으로 보고 멈춘다.
                            (b"\x00User-agent: *\n\x00Disallow: /\n", unruled),
                            (b"Please allow: this\nUser-agent: *\nDisallow: /\n", unruled),
                            # UTF-8이 아닌 주석이 있어도 함께 적힌 규칙은 원문이라 멈춘다.
                            ("# 안내\nUser-agent: *\nDisallow: /\n".encode("cp949"), "robots.txt를 UTF-8로 읽을 수 없습니다."),
                            ("규칙".encode("cp949") + b"\nUser-agent: *\nDisallow: /\n", "robots.txt를 UTF-8로 읽을 수 없습니다."),
                            ("\ufeff \n\t<p>User-agent: *\nDisallow: /".encode(), unruled),
                            (b"<html><body>\nUser-agent: *\nDisallow: /\n</body></html>", unruled),
                            (b"User-agent: *\nCrawl-delay: soon\n",
                             "robots.txt의 Crawl-delay를 읽을 수 없어 요청 간격을 확정할 수 없습니다.")):
            with self.subTest(body=body):
                entry, rules, _, _ = self.run_policy(lambda: body)
                self.assertEqual((set(entry), entry["status"], entry["error"], rules),
                                 (RAW_KEYS | {"error"}, "parse_failed", error, None))
        # 모르는 요청 오류는 원문을 못 받은 것인지 확정할 수 없어 멈춘다.
        entry, rules, _, _ = self.run_policy(unknown_error)
        self.assertEqual((entry, rules), ({"source_url": OPTIONS["url"], "status": "fetch_failed", "error": "x"}, None))

    def test_verify_rederives_state_and_rejects_tampering(self):
        with served(400):
            http, *_ = self.run_policy(real_fetch)
        with served(side_effect=TimeoutError):
            dropped, *_ = self.run_policy(real_fetch)
        stopped, *_ = self.run_policy(unknown_error)
        cases = [(http, {"status": "fetch_failed"}, {"http_status": 404}, {"http_status": "400"}, {"http_status": 400.0},
                  {"http_status": True}, {"http_status": 200, "error": f"{SOURCE} HTTP 응답 오류(200)."},
                  {"error": "x"}, {"file": "robots.txt"}, {"sha256": "0" * 64}, {"source_url": "https://evil.example/robots.txt"}),
                 (dropped, {"status": "fetch_failed"}, {"error": "x"}, {"error": None}, {"http_status": 504}),
                 (stopped, {"status": "unavailable"}, {"status": "unavailable", "error": f"{SOURCE} HTTP 응답 오류(400)."},
                  # http_status를 지운 HTTP 오류나 빈 문구는 fetch_rules가 남길 수 없다.
                  {"error": f"{SOURCE} HTTP 응답 오류(400)."}, {"error": ""})]
        for entry, *changes in cases:
            for change in changes:
                with self.subTest(entry=entry, change=change), self.assertRaises(ValueError):
                    verify_rules(-1, {**entry, **change}, **OPTIONS)
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                verify_rules(-1, {key: value for key, value in entry.items() if key != "error"}, **OPTIONS)
        for body, changes in (
            (BLOCKED, ({"status": "allowed"}, {"status": "unavailable"}, {"error": "x"}, {"http_status": 400},
                       {"sha256": "0" * 64}, {"fetched_at": "x"}, {"file": "list-1.html"})),
            (b"User-agent: *\nDisallow: /admin/\n", ({"status": "disallowed"}, {"status": "not_robots"}, {"error": "x"})),
            (b"User-agent: *\nDisalow: /\n", ({"status": "disallowed"}, {"error": "x"}, {"error": None})),
        ):
            entry, _, directory, path = self.run_policy(lambda: body)
            for change in changes:
                with self.subTest(body=body, change=change), self.assertRaises(ValueError):
                    verify_rules(directory, {**entry, **change}, **OPTIONS)
            # 원본을 바꾸면 해시가, 해시까지 맞추면 다시 낸 상태가 어긋난다.
            denied = b"User-agent: *\nDisallow: /\n"
            (path / "robots.txt").write_bytes(denied)
            for change in ({}, {"sha256": hashlib.sha256(denied).hexdigest()}):
                with self.subTest(body=body, raw=change), self.assertRaises(ValueError):
                    verify_rules(directory, {**entry, **change}, **OPTIONS)


if __name__ == "__main__":
    unittest.main()
