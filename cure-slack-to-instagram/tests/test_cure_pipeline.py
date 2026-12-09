#!/usr/bin/env python3
"""End-to-end tests for cure-slack-to-instagram pipeline and browser poster dry-run."""

from __future__ import annotations

import datetime as dt
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
PIPELINE_SCRIPT = SKILL_DIR / "scripts" / "cure_pipeline.py"
IG_SCRIPT = SKILL_DIR / "scripts" / "instagram_browser_post.mjs"
JST = dt.timezone(dt.timedelta(hours=9))


def jst_ts(year: int, month: int, day: int, hour: int = 10, minute: int = 0) -> str:
    return f"{dt.datetime(year, month, day, hour, minute, tzinfo=JST).timestamp():.6f}"


class MockSlackHandler(http.server.BaseHTTPRequestHandler):
    messages: list[dict] = []
    files_payload: dict[str, bytes] = {}
    expected_token: str = "xoxb-test-token"

    def log_message(self, format: str, *args) -> None:
        return

    def do_GET(self) -> None:
        auth = self.headers.get("Authorization", "")
        if auth != f"Bearer {self.expected_token}":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"ok": false, "error": "invalid_auth"}')
            return

        if self.path.startswith("/conversations.history"):
            body = json.dumps({"ok": True, "messages": self.messages}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path.startswith("/files/"):
            key = self.path.split("/files/", 1)[1]
            data = self.files_payload.get(key)
            if data is None:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_response(404)
        self.end_headers()


class CurePipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config_path = self.root / "config.json"
        self.ledger_path = self.root / "ledger.json"
        self.work_dir = self.root / "work"
        self.drive_dir = self.root / "drive"

        self.config = {
            "version": 1,
            "timezone": "Asia/Tokyo",
            "slack": {
                "channel_id": "C_CURE_TEST",
                "bot_token_env": "SLACK_BOT_TOKEN",
                "lookback_hours": 48,
                "exclude_keywords": ["非公開", "投稿NG"],
            },
            "storage": {"local_work_dir": str(self.work_dir)},
            "google_drive": {
                "mode": "local_sync",
                "local_sync_dir": str(self.drive_dir),
            },
            "instagram": {
                "account_handle": "@cure_test",
                "max_photos_per_post": 10,
                "default_hashtags": ["#CURE", "#JPSA"],
            },
            "tournaments": [
                {
                    "id": "2026-chiba",
                    "name": "JPSA 2026 千葉オープン",
                    "location": "千葉県一宮町",
                    "start_date": "2026-12-10",
                    "end_date": "2026-12-13",
                    "drive_folder": "2026_JPSA_千葉オープン",
                    "hashtags": ["#千葉オープン", "#CURE"],
                },
                {
                    "id": "2026-shonan",
                    "name": "JPSA 2026 湘南オープン",
                    "location": "神奈川県藤沢市",
                    "start_date": "2026-12-20",
                    "end_date": "2026-12-22",
                    "drive_folder": "2026_JPSA_湘南オープン",
                    "hashtags": ["#湘南オープン"],
                },
            ],
        }
        self.config_path.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def run_cli(self, *args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        env = os.environ.copy()
        if env_extra:
            env.update(env_extra)
        return subprocess.run(
            [sys.executable, str(PIPELINE_SCRIPT), *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def test_init_config(self) -> None:
        out = self.root / "generated.json"
        res = self.run_cli("init-config", "--output", str(out))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(out.exists())
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], 1)
        self.assertIn("tournaments", data)

    def test_check_schedule_boundaries(self) -> None:
        for date_str, expected in [
            ("2026-12-09", False),
            ("2026-12-10", True),
            ("2026-12-12", True),
            ("2026-12-13", True),
            ("2026-12-14", False),
        ]:
            res = self.run_cli("check-schedule", "--config", str(self.config_path), "--date", date_str)
            self.assertEqual(res.returncode, 0, res.stderr)
            payload = json.loads(res.stdout)
            self.assertEqual(payload["active"], expected, f"date={date_str}")

    def test_end_to_end_slack_to_drive_to_batch_and_caption(self) -> None:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockSlackHandler)
        port = server.server_address[1]
        base_url = f"http://127.0.0.1:{port}"

        MockSlackHandler.files_payload = {
            "f0_pre.jpg": b"\xff\xd8\xff\xe0MOCK_PRE_TOURNAMENT",
            "f1.jpg": b"\xff\xd8\xff\xe0MOCK_JPG_1",
            "f2_noext": b"\xff\xd8\xff\xe0MOCK_JPG_2",
            "f2_dup.jpg": b"\xff\xd8\xff\xe0MOCK_JPG_2",
            "f3_private.jpg": b"\xff\xd8\xff\xe0MOCK_PRIVATE",
            "f4_anim.gif": b"GIF89aMOCK_GIF",
        }
        MockSlackHandler.messages = [
            {
                "ts": jst_ts(2026, 12, 9, 22, 0),
                "user": "U_DOC0",
                "text": "大会前日の準備写真",
                "files": [
                    {
                        "id": "F000",
                        "name": "pre_day.jpg",
                        "mimetype": "image/jpeg",
                        "url_private_download": f"{base_url}/files/f0_pre.jpg",
                    }
                ],
            },
            {
                "ts": jst_ts(2026, 12, 10, 23, 30),
                "user": "U_DOC1",
                "text": "選手Aの処置メモ（生メモは既定で公開しない）",
                "files": [
                    {
                        "id": "F001",
                        "name": "morning_tent.jpg",
                        "mimetype": "image/jpeg",
                        "url_private_download": f"{base_url}/files/f1.jpg",
                    }
                ],
            },
            {
                "ts": jst_ts(2026, 12, 11, 8, 15),
                "user": "U_NURSE1",
                "text": "ビーチでの待機中の様子です",
                "files": [
                    {
                        "id": "F002",
                        "name": "beach_standby",
                        "mimetype": "image/jpeg",
                        "url_private_download": f"{base_url}/files/f2_noext",
                    },
                    {
                        "id": "F002_DUP",
                        "name": "beach_standby_copy.jpg",
                        "mimetype": "image/jpeg",
                        "url_private_download": f"{base_url}/files/f2_dup.jpg",
                    },
                    {
                        "id": "F004_GIF",
                        "name": "reaction.gif",
                        "mimetype": "image/gif",
                        "url_private_download": f"{base_url}/files/f4_anim.gif",
                    },
                ],
            },
            {
                "ts": jst_ts(2026, 12, 11, 9, 0),
                "user": "U_DOC2",
                "text": "投稿NG 処置メモ確認用",
                "files": [
                    {
                        "id": "F003",
                        "name": "private.jpg",
                        "mimetype": "image/jpeg",
                        "url_private_download": f"{base_url}/files/f3_private.jpg",
                    }
                ],
            },
        ]

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            env = {
                "SLACK_BOT_TOKEN": "xoxb-test-token",
                "CURE_SLACK_API_BASE": base_url,
            }
            # Run on 2026-12-11 morning: F000 (12-09) must be skipped as out-of-window,
            # F001 (12-10 23:30 JST) must be stored under 2026-12-10,
            # F002 (12-11 08:15 JST, no extension) must be stored under 2026-12-11 with .jpg,
            # F004_GIF must be ignored.
            res = self.run_cli(
                "fetch-slack",
                "--config",
                str(self.config_path),
                "--ledger",
                str(self.ledger_path),
                "--date",
                "2026-12-11",
                env_extra=env,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            out = json.loads(res.stdout)
            self.assertEqual(out["fetched"], 2)
            self.assertEqual(out["skipped_duplicate"], 1)
            self.assertEqual(out["skipped_excluded"], 1)
            self.assertEqual(out["skipped_out_of_window"], 1)

            drive_day10 = self.drive_dir / "2026_JPSA_千葉オープン" / "2026-12-10"
            drive_day11 = self.drive_dir / "2026_JPSA_千葉オープン" / "2026-12-11"
            self.assertTrue((drive_day10 / "F001_morning_tent.jpg").exists())
            self.assertTrue((drive_day11 / "F002_beach_standby.jpg").exists())
            self.assertFalse((drive_day11 / "F003_private.jpg").exists())
            self.assertFalse((drive_day11 / "F004_GIF_reaction.gif").exists())

            # Re-running fetch-slack should fetch 0 new items
            res2 = self.run_cli(
                "fetch-slack",
                "--config",
                str(self.config_path),
                "--ledger",
                str(self.ledger_path),
                "--date",
                "2026-12-11",
                env_extra=env,
            )
            self.assertEqual(res2.returncode, 0, res2.stderr)
            self.assertEqual(json.loads(res2.stdout)["fetched"], 0)

            # Inject a pending photo from a second tournament to verify next-batch never mixes tournaments
            ledger_data = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            shonan_img = self.work_dir / "2026-shonan" / "2026-12-20" / "F999_shonan.jpg"
            shonan_img.parent.mkdir(parents=True, exist_ok=True)
            shonan_img.write_bytes(b"\xff\xd8\xff\xe0MOCK_SHONAN")
            ledger_data["items"]["F999"] = {
                "id": "F999",
                "tournament_id": "2026-shonan",
                "date": "2026-12-20",
                "status": "pending",
                "local_path": str(shonan_img),
                "message_ts": jst_ts(2026, 12, 20, 9, 0),
                "drive_synced": True,
            }
            self.ledger_path.write_text(json.dumps(ledger_data, ensure_ascii=False, indent=2), encoding="utf-8")

            # next-batch without --tournament must return only 2026-chiba items, never mixing 2026-shonan
            batch_res = self.run_cli(
                "next-batch",
                "--config",
                str(self.config_path),
                "--ledger",
                str(self.ledger_path),
            )
            self.assertEqual(batch_res.returncode, 0, batch_res.stderr)
            batch = json.loads(batch_res.stdout)
            self.assertEqual(batch["tournament_id"], "2026-chiba")
            self.assertEqual(batch["count"], 2)
            self.assertEqual(batch["ids"], ["F001", "F002"])

            # build-caption must NOT leak raw Slack notes by default
            cap_res = self.run_cli(
                "build-caption",
                "--config",
                str(self.config_path),
                "--tournament",
                "2026-chiba",
                "--batch-json",
                batch_res.stdout,
            )
            self.assertEqual(cap_res.returncode, 0, cap_res.stderr)
            caption = cap_res.stdout
            self.assertIn("JPSA 2026 千葉オープン", caption)
            self.assertNotIn("選手Aの処置メモ", caption)
            self.assertEqual(caption.count("#CURE"), 1)
            self.assertIn("#千葉オープン", caption)

            # --publish without --expected-account must fail fast
            caption_file = self.root / "caption.txt"
            caption_file.write_text(caption, encoding="utf-8")
            ig_fail = subprocess.run(
                [
                    "node",
                    str(IG_SCRIPT),
                    "--dry-run",
                    "--publish",
                    "--images",
                    *batch["image_paths"],
                    "--caption-file",
                    str(caption_file),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(ig_fail.returncode, 0)
            self.assertIn("--expected-account", ig_fail.stderr)

            # Validate Node.js Instagram browser poster dry-run with --expected-account
            ig_res = subprocess.run(
                [
                    "node",
                    str(IG_SCRIPT),
                    "--dry-run",
                    "--cdp-url",
                    "http://127.0.0.1:9222",
                    "--expected-account",
                    "@cure_test",
                    "--publish",
                    "--images",
                    *batch["image_paths"],
                    "--caption-file",
                    str(caption_file),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(ig_res.returncode, 0, ig_res.stderr)
            ig_out = json.loads(ig_res.stdout)
            self.assertTrue(ig_out["ok"])
            self.assertTrue(ig_out["dry_run"])
            self.assertEqual(ig_out["expected_account"], "cure_test")
            self.assertEqual(len(ig_out["images"]), 2)

            # mark-posted transitions ledger items to posted
            mark_res = self.run_cli("mark-posted", "--ledger", str(self.ledger_path), "--ids", "F001,F002")
            self.assertEqual(mark_res.returncode, 0, mark_res.stderr)

            stat_res = self.run_cli("status", "--ledger", str(self.ledger_path))
            self.assertEqual(stat_res.returncode, 0, stat_res.stderr)
            stat = json.loads(stat_res.stdout)
            self.assertEqual(stat["posted"], 2)
            self.assertEqual(stat["pending"], 1)  # F999 from 2026-shonan
            self.assertEqual(stat["skipped"], 1)
            self.assertEqual(stat["drive_synced"], 3)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
