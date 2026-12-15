"""验证码服务端单元测试。

运行方式（在项目根目录）：
    python3 -m unittest discover -s tests -p "test_*.py" -v

不依赖网络与运行中的服务，全部在进程内直接调用 captcha 模块。
"""
from __future__ import annotations

import base64
import io
import os
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import captcha
from PIL import Image


IP = "203.0.113.9"


def clear_state() -> None:
    with captcha._lock:
        captcha._challenges.clear()
        captcha._passes.clear()
        captcha._rates.clear()
        captcha._prune_locked(0)
    with captcha._stats_lock:
        captcha._stats.update(
            {"issued": 0, "passed": 0, "failed": 0, "rate_limited": 0, "started": time.time()}
        )


def new_challenge(ip: str = IP) -> tuple[str, int]:
    data = captcha.issue(ip)
    with captcha._lock:
        x = int(captcha._challenges[data["challenge"]]["x"])
    return data["challenge"], x


def good_trail_x(x: int) -> list[int]:
    return [0, round(x * 0.3), round(x * 0.6), round(x * 0.85), x]


def good_trail() -> list[int]:
    return [0, 1, 2, 1, 0]


def solve(ip: str = IP, scope: str = "login") -> dict:
    cid, x = new_challenge(ip)
    return captcha.check(ip, cid, x, good_trail(), good_trail_x(x), scope)


class CaptchaUnitTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_state()
        self._min_elapsed = captcha.MIN_ELAPSED
        captcha.MIN_ELAPSED = 0.0

    def tearDown(self) -> None:
        captcha.MIN_ELAPSED = self._min_elapsed
        clear_state()

    def test_issue_payload_and_geometry(self) -> None:
        sizes = set()
        for _ in range(25):
            data = captcha.issue(IP)
            self.assertEqual(set(data.keys()), {"bg", "piece", "challenge"})
            self.assertRegex(data["challenge"], r"^[0-9a-f]{32}$")
            self.assertTrue(data["bg"].startswith("data:image/jpeg;base64,"))
            self.assertTrue(data["piece"].startswith("data:image/png;base64,"))
            with captcha._lock:
                x = int(captcha._challenges[data["challenge"]]["x"])
            self.assertGreaterEqual(x, 40)
            self.assertLessEqual(x, 210)
            sizes.add(x)
        self.assertGreater(len(sizes), 3, "题目位置应随机变化")

        data = captcha.issue(IP)
        bg = Image.open(io.BytesIO(base64.b64decode(data["bg"].split(",", 1)[1])))
        piece = Image.open(io.BytesIO(base64.b64decode(data["piece"].split(",", 1)[1])))
        self.assertEqual(bg.size, (captcha.WIDTH, captcha.HEIGHT))
        self.assertEqual(bg.format, "JPEG")
        self.assertEqual(piece.mode, "RGBA")
        # 横向最多一个凸起，拼图块宽度不超过方形加一个凸起
        self.assertLessEqual(piece.size[0], captcha.SIDE + captcha.RADIUS * 2 + 2)
        self.assertEqual(data.get("y"), None)

    def test_random_shapes_and_tones_are_valid(self) -> None:
        shapes = set()
        mask_size = {}
        for _ in range(40):
            data = captcha.issue(IP)
            item = captcha._challenges[data["challenge"]]
            self.assertTrue(40 <= item["x"] <= captcha.MAX_X)
            piece = Image.open(io.BytesIO(base64.b64decode(data["piece"].split(",", 1)[1])))
            mask_size[piece.size[0]] = mask_size.get(piece.size[0], 0) + 1
        self.assertTrue(mask_size, "应能生成不同宽度的拼图块")
        self.assertLessEqual(max(mask_size), captcha.SIDE + captcha.RADIUS * 2 + 2)
        self.assertGreaterEqual(min(mask_size), captcha.SIDE - 2)

    def test_pass_ticket_is_one_time_and_scoped(self) -> None:
        result = solve(IP, "login")
        self.assertTrue(result["ok"])
        self.assertTrue(captcha.verify_pass(IP, result["ticket"], result["randstr"], result["check"], "login"))
        self.assertFalse(captcha.verify_pass(IP, result["ticket"], result["randstr"], result["check"], "login"))

        scoped = solve(IP, "feedback")
        self.assertFalse(captcha.verify_pass(IP, scoped["ticket"], scoped["randstr"], scoped["check"], "login"))
        # 跨用途校验失败时通行证已作废，正确用途也不能再用
        self.assertFalse(captcha.verify_pass(IP, scoped["ticket"], scoped["randstr"], scoped["check"], "feedback"))

    def test_pass_bound_to_ip_and_ttl(self) -> None:
        result = solve(IP, "login")
        self.assertFalse(captcha.verify_pass("198.51.100.7", result["ticket"], result["randstr"], result["check"], "login"))

        result = solve(IP, "login")
        with captcha._lock:
            captcha._passes[result["ticket"]]["time"] = time.time() - captcha.PASS_TTL - 1
        self.assertFalse(captcha.verify_pass(IP, result["ticket"], result["randstr"], result["check"], "login"))

    def test_challenge_bound_to_ip(self) -> None:
        cid, x = new_challenge(IP)
        with self.assertRaises(captcha.CaptchaError):
            captcha.check("198.51.100.7", cid, x, good_trail(), good_trail_x(x), "login")
        # 其他 IP 的失败不应消耗本题次数，原 IP 仍可通过
        with captcha._lock:
            self.assertEqual(captcha._challenges[cid]["tries"], 0)
        ok = captcha.check(IP, cid, x, good_trail(), good_trail_x(x), "login")
        self.assertTrue(ok["ticket"])

    def test_trail_validation(self) -> None:
        cases = [
            ("missing trailX", None),
            ("end mismatch", "end"),
            ("pullback", "pullback"),
            ("length mismatch", "len"),
            ("nan", "nan"),
            ("inf", "inf"),
            ("short trail", "short"),
        ]
        for name, kind in cases:
            cid, x = new_challenge(IP)
            trail_x = good_trail_x(x)
            trail = good_trail()
            offset = x
            if kind is None:
                trail_x = None
            elif kind == "end":
                trail_x = [0, 10, 20, 30, max(0, x - 20)]
            elif kind == "pullback":
                trail_x = [0, x, 0, x, x]
            elif kind == "len":
                trail_x = [0, 1, x]
            elif kind == "nan":
                trail_x = [0, float("nan"), round(x * 0.6), x, x]
            elif kind == "inf":
                trail_x = [0, float("inf"), round(x * 0.6), x, x]
            elif kind == "short":
                trail = [0, 1]
                trail_x = [0, x]
            with self.subTest(case=name):
                with self.assertRaises(captcha.CaptchaError):
                    captcha.check(IP, cid, offset, trail, trail_x, "login")

    def test_bad_offset_and_scope(self) -> None:
        cid, x = new_challenge(IP)
        wrong = 0 if x > 20 else captcha.WIDTH
        with self.assertRaises(captcha.CaptchaError):
            captcha.check(IP, cid, wrong, good_trail(), good_trail_x(x), "login")
        cid, x = new_challenge(IP)
        for scope in ("", "other", None, 123):
            with self.assertRaises(captcha.CaptchaError):
                captcha.check(IP, cid, x, good_trail(), good_trail_x(x), scope)
        for offset in (True, False, float("nan"), float("inf"), "100", None):
            cid, x = new_challenge(IP)
            with self.assertRaises(captcha.CaptchaError):
                captcha.check(IP, cid, offset, good_trail(), good_trail_x(x), "login")

    def test_min_elapsed(self) -> None:
        captcha.MIN_ELAPSED = 0.3
        cid, x = new_challenge(IP)
        with self.assertRaises(captcha.CaptchaError):
            captcha.check(IP, cid, x, good_trail(), good_trail_x(x), "login")

    def test_expiry_and_max_tries(self) -> None:
        cid, x = new_challenge(IP)
        with captcha._lock:
            captcha._challenges[cid]["issued"] = time.time() - captcha.TTL - 1
        with self.assertRaises(captcha.CaptchaError) as ctx:
            captcha.check(IP, cid, x, good_trail(), good_trail_x(x), "login")
        self.assertIn("过期", str(ctx.exception))
        with captcha._lock:
            self.assertNotIn(cid, captcha._challenges)

        cid, x = new_challenge(IP)
        for _ in range(captcha.MAX_TRIES):
            with self.assertRaises(captcha.CaptchaError):
                captcha.check(IP, cid, 0 if x > 20 else captcha.WIDTH, good_trail(), good_trail_x(x), "login")
        with captcha._lock:
            self.assertNotIn(cid, captcha._challenges)
        with self.assertRaises(captcha.CaptchaError):
            captcha.check(IP, cid, x, good_trail(), good_trail_x(x), "login")

    def test_rate_limits(self) -> None:
        old_issue, old_check = captcha.ISSUE_LIMIT, captcha.CHECK_LIMIT
        captcha.ISSUE_LIMIT, captcha.CHECK_LIMIT = 2, 2
        try:
            captcha.issue(IP)
            captcha.issue(IP)
            with self.assertRaises(captcha.CaptchaRateError):
                captcha.issue(IP)
            self.assertEqual(captcha.stats()["rate_limited"], 1)

            clear_state()
            captcha.MIN_ELAPSED = 0.0
            for _ in range(2):
                with self.assertRaises(captcha.CaptchaError):
                    captcha.check(IP, "0" * 32, 10, good_trail(), good_trail_x(10), "login")
            with self.assertRaises(captcha.CaptchaRateError):
                captcha.check(IP, "0" * 32, 10, good_trail(), good_trail_x(10), "login")
            self.assertEqual(captcha.stats()["rate_limited"], 1)
        finally:
            captcha.ISSUE_LIMIT, captcha.CHECK_LIMIT = old_issue, old_check

    def test_concurrent_ticket_consumption(self) -> None:
        result = solve(IP, "login")
        args = (IP, result["ticket"], result["randstr"], result["check"], "login")

        def consume(_: int) -> bool:
            return captcha.verify_pass(*args)

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(consume, range(24)))
        self.assertEqual(results.count(True), 1, "同一通行证并发消费只应成功一次")

    def test_stats_counters(self) -> None:
        self.assertEqual(captcha.stats()["issued"], 0)
        solve(IP, "login")
        with self.assertRaises(captcha.CaptchaError):
            captcha.check(IP, "0" * 32, 10, good_trail(), good_trail_x(10), "login")
        st = captcha.stats()
        self.assertEqual(st["issued"], 1)
        self.assertEqual(st["passed"], 1)
        self.assertEqual(st["failed"], 1)
        self.assertEqual(st["rate_limited"], 0)
        self.assertEqual(st["active_challenges"], 0)
        self.assertGreaterEqual(st["active_passes"], 0)

    def test_env_override_helpers(self) -> None:
        with mock.patch.dict(os.environ, {"CAPTCHA_TEST_INT": "42"}):
            self.assertEqual(captcha._env_int("CAPTCHA_TEST_INT", 10, 1, 100), 42)
        with mock.patch.dict(os.environ, {"CAPTCHA_TEST_INT": "999"}):
            self.assertEqual(captcha._env_int("CAPTCHA_TEST_INT", 10, 1, 100), 100)
        with mock.patch.dict(os.environ, {"CAPTCHA_TEST_INT": "abc"}):
            self.assertEqual(captcha._env_int("CAPTCHA_TEST_INT", 10, 1, 100), 10)
        with mock.patch.dict(os.environ, {"CAPTCHA_TEST_FLOAT": "1.25"}):
            self.assertAlmostEqual(captcha._env_float("CAPTCHA_TEST_FLOAT", 0.4, 0.0, 10.0), 1.25)


if __name__ == "__main__":
    unittest.main(verbosity=2)
