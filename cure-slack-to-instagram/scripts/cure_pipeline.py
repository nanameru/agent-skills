#!/usr/bin/env python3
"""CURE Slack -> Google Drive -> Instagram pipeline CLI (Python 3 stdlib only)."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

JST = dt.timezone(dt.timedelta(hours=9))
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
MIME_TO_EXTENSION = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
}
SLACK_API_BASE = os.environ.get("CURE_SLACK_API_BASE", "https://slack.com/api").rstrip("/")
SKILL_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_CONFIG_PATH = SKILL_ROOT / "references" / "config.example.json"


def expand_path(raw: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(raw))).resolve()


def parse_iso_date(value: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value)
    except ValueError as exc:
        raise SystemExit(f"Invalid date '{value}' (expected YYYY-MM-DD): {exc}") from exc


def today_jst() -> dt.date:
    return dt.datetime.now(JST).date()


def load_json(path: Path, default: Any | None = None) -> Any:
    if not path.exists():
        if default is not None:
            return default
        raise SystemExit(f"File not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load_ledger(path: Path) -> dict[str, Any]:
    return load_json(path, default={"version": 1, "items": {}})


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w.\-]+", "_", name).strip("._")
    return cleaned or "photo.jpg"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_active_tournament(config: dict[str, Any], target_date: dt.date) -> dict[str, Any] | None:
    for tournament in config.get("tournaments", []):
        start = parse_iso_date(tournament["start_date"])
        end = parse_iso_date(tournament["end_date"])
        if start <= target_date <= end:
            return tournament
    return None


def find_tournament_by_id(config: dict[str, Any], tournament_id: str) -> dict[str, Any]:
    for tournament in config.get("tournaments", []):
        if tournament.get("id") == tournament_id:
            return tournament
    raise SystemExit(f"Tournament id '{tournament_id}' not found in config")


def slack_api_get(endpoint: str, token: str, params: dict[str, Any]) -> dict[str, Any]:
    query = urllib.parse.urlencode(params)
    url = f"{SLACK_API_BASE}/{endpoint}?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "cure-slack-to-instagram/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise SystemExit(f"Slack API request failed ({endpoint}): {exc}") from exc
    if not payload.get("ok"):
        raise SystemExit(f"Slack API error ({endpoint}): {payload.get('error', 'unknown_error')}")
    return payload


def download_slack_file(url: str, token: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "User-Agent": "cure-slack-to-instagram/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            dest.write_bytes(resp.read())
    except urllib.error.URLError as exc:
        raise SystemExit(f"Failed to download Slack file ({url}): {exc}") from exc


def is_image_file(file_obj: dict[str, Any]) -> bool:
    mimetype = str(file_obj.get("mimetype") or "").lower().split(";", 1)[0].strip()
    if mimetype:
        return mimetype in MIME_TO_EXTENSION
    name = str(file_obj.get("name") or "").lower()
    return Path(name).suffix in IMAGE_EXTENSIONS


def ensure_supported_extension(filename: str, file_obj: dict[str, Any]) -> str:
    if Path(filename).suffix.lower() in IMAGE_EXTENSIONS:
        return filename
    mimetype = str(file_obj.get("mimetype") or "").lower().split(";", 1)[0].strip()
    ext = MIME_TO_EXTENSION.get(mimetype, ".jpg")
    return f"{filename}{ext}"


def sync_file_to_drive(
    local_path: Path,
    config: dict[str, Any],
    tournament: dict[str, Any],
    date_str: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    drive_cfg = config.get("google_drive", {})
    mode = drive_cfg.get("mode", "local_sync")
    folder_name = tournament.get("drive_folder") or tournament.get("id", "unknown")

    if mode == "local_sync":
        raw_root = drive_cfg.get("local_sync_dir")
        if not raw_root:
            raise SystemExit("google_drive.local_sync_dir is required when mode='local_sync'")
        dest_dir = expand_path(raw_root) / folder_name / date_str
        dest_path = dest_dir / local_path.name
        if not dry_run:
            dest_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(local_path, dest_path)
        return {"mode": "local_sync", "destination": str(dest_path), "synced": not dry_run}

    if mode == "rclone":
        remote = drive_cfg.get("rclone_remote")
        if not remote:
            raise SystemExit("google_drive.rclone_remote is required when mode='rclone'")
        dest_remote = f"{remote.rstrip('/')}/{folder_name}/{date_str}"
        if not dry_run:
            rclone_bin = shutil.which("rclone")
            if not rclone_bin:
                raise SystemExit("rclone executable not found in PATH")
            proc = subprocess.run(
                [rclone_bin, "copy", str(local_path), dest_remote],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0:
                raise SystemExit(f"rclone copy failed: {proc.stderr.strip()}")
        return {"mode": "rclone", "destination": f"{dest_remote}/{local_path.name}", "synced": not dry_run}

    if mode == "none":
        return {"mode": "none", "destination": None, "synced": False}

    raise SystemExit(f"Unsupported google_drive.mode: {mode}")


def cmd_init_config(args: argparse.Namespace) -> None:
    out_path = expand_path(args.output)
    if out_path.exists() and not args.force:
        raise SystemExit(f"Config already exists: {out_path} (use --force to overwrite)")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(EXAMPLE_CONFIG_PATH, out_path)
    print(json.dumps({"ok": True, "config_path": str(out_path)}, ensure_ascii=False))


def cmd_check_schedule(args: argparse.Namespace) -> None:
    config = load_json(expand_path(args.config))
    target_date = parse_iso_date(args.date) if args.date else today_jst()
    active = find_active_tournament(config, target_date)
    result = {
        "date": target_date.isoformat(),
        "active": active is not None,
        "tournament": active,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_fetch_slack(args: argparse.Namespace) -> None:
    config = load_json(expand_path(args.config))
    ledger_path = expand_path(args.ledger)
    ledger = load_ledger(ledger_path)

    target_date = parse_iso_date(args.date) if args.date else today_jst()
    if args.tournament:
        tournament = find_tournament_by_id(config, args.tournament)
    else:
        tournament = find_active_tournament(config, target_date)
        if tournament is None:
            print(
                json.dumps(
                    {
                        "ok": True,
                        "skipped": True,
                        "reason": f"No active tournament on {target_date.isoformat()}",
                        "fetched": 0,
                    },
                    ensure_ascii=False,
                )
            )
            return

    slack_cfg = config.get("slack", {})
    channel_id = args.channel or slack_cfg.get("channel_id")
    if not channel_id:
        raise SystemExit("Slack channel_id is required in config or --channel")
    token_env = slack_cfg.get("bot_token_env", "SLACK_BOT_TOKEN")
    token = os.environ.get(token_env, "").strip()
    if not token:
        raise SystemExit(f"Missing Slack bot token in environment variable '{token_env}'")

    lookback_hours = int(args.lookback_hours or slack_cfg.get("lookback_hours", 48))
    start_date = parse_iso_date(tournament["start_date"])
    end_date = parse_iso_date(tournament["end_date"])
    tournament_start_ts = dt.datetime.combine(start_date, dt.time.min, tzinfo=JST).timestamp()
    lookback_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=lookback_hours)).timestamp()
    oldest_ts = max(lookback_ts, tournament_start_ts)
    exclude_keywords = [kw.lower() for kw in slack_cfg.get("exclude_keywords", [])]

    work_root = expand_path(config.get("storage", {}).get("local_work_dir", "~/.cure-instagram/photos"))
    known_hashes = {
        item.get("sha256")
        for item in ledger["items"].values()
        if item.get("sha256")
    }

    fetched: list[dict[str, Any]] = []
    skipped_excluded = 0
    skipped_duplicate = 0
    skipped_out_of_window = 0
    cursor: str | None = None

    while True:
        params: dict[str, Any] = {
            "channel": channel_id,
            "oldest": f"{oldest_ts:.6f}",
            "limit": 100,
        }
        if cursor:
            params["cursor"] = cursor
        payload = slack_api_get("conversations.history", token, params)
        messages = payload.get("messages", [])

        for msg in messages:
            raw_ts = msg.get("ts")
            if raw_ts is not None:
                try:
                    msg_date = dt.datetime.fromtimestamp(float(raw_ts), tz=JST).date()
                except (TypeError, ValueError):
                    msg_date = target_date
            else:
                msg_date = target_date

            if msg_date < start_date or msg_date > end_date:
                skipped_out_of_window += len(msg.get("files", []))
                continue

            photo_date_str = msg_date.isoformat()
            text = str(msg.get("text") or "").strip()
            text_lower = text.lower()
            excluded = any(kw in text_lower for kw in exclude_keywords)

            for file_obj in msg.get("files", []):
                file_id = str(file_obj.get("id") or "")
                if not file_id or not is_image_file(file_obj):
                    continue
                if file_id in ledger["items"]:
                    skipped_duplicate += 1
                    continue

                if excluded:
                    skipped_excluded += 1
                    if not args.dry_run:
                        ledger["items"][file_id] = {
                            "id": file_id,
                            "tournament_id": tournament["id"],
                            "status": "skipped",
                            "skip_reason": "exclude_keyword",
                            "message_text": text,
                            "message_ts": msg.get("ts"),
                            "slack_user": msg.get("user"),
                            "created_at": dt.datetime.now(JST).isoformat(),
                        }
                    continue

                download_url = file_obj.get("url_private_download") or file_obj.get("url_private")
                if not download_url:
                    continue

                raw_name = ensure_supported_extension(
                    sanitize_filename(str(file_obj.get("name") or f"{file_id}.jpg")),
                    file_obj,
                )
                local_name = f"{file_id}_{raw_name}"
                local_path = work_root / tournament["id"] / photo_date_str / local_name

                if args.dry_run:
                    fetched.append(
                        {
                            "id": file_id,
                            "name": raw_name,
                            "date": photo_date_str,
                            "local_path": str(local_path),
                            "dry_run": True,
                        }
                    )
                    continue

                download_slack_file(download_url, token, local_path)
                digest = sha256_file(local_path)
                if digest in known_hashes:
                    local_path.unlink(missing_ok=True)
                    skipped_duplicate += 1
                    continue
                known_hashes.add(digest)

                drive_result = (
                    {"mode": "skipped", "destination": None, "synced": False}
                    if args.no_drive_sync
                    else sync_file_to_drive(local_path, config, tournament, photo_date_str, dry_run=False)
                )

                record = {
                    "id": file_id,
                    "tournament_id": tournament["id"],
                    "date": photo_date_str,
                    "status": "pending",
                    "local_path": str(local_path),
                    "sha256": digest,
                    "original_name": raw_name,
                    "message_text": text,
                    "message_ts": msg.get("ts"),
                    "slack_user": msg.get("user"),
                    "drive_synced": bool(drive_result["synced"]),
                    "drive_destination": drive_result["destination"],
                    "created_at": dt.datetime.now(JST).isoformat(),
                }
                ledger["items"][file_id] = record
                fetched.append(record)

        cursor = (payload.get("response_metadata") or {}).get("next_cursor") or None
        if not cursor:
            break

    if not args.dry_run:
        save_json(ledger_path, ledger)

    print(
        json.dumps(
            {
                "ok": True,
                "tournament_id": tournament["id"],
                "fetched": len(fetched),
                "skipped_duplicate": skipped_duplicate,
                "skipped_excluded": skipped_excluded,
                "skipped_out_of_window": skipped_out_of_window,
                "items": fetched,
            },
            ensure_ascii=False,
            indent=2,
        )
    )


def cmd_sync_drive(args: argparse.Namespace) -> None:
    config = load_json(expand_path(args.config))
    ledger_path = expand_path(args.ledger)
    ledger = load_ledger(ledger_path)

    synced_count = 0
    for item in ledger["items"].values():
        if item.get("status") == "skipped" or item.get("drive_synced"):
            continue
        local_path = Path(item["local_path"])
        if not local_path.exists():
            continue
        tournament = find_tournament_by_id(config, item["tournament_id"])
        date_str = item.get("date") or today_jst().isoformat()
        drive_result = sync_file_to_drive(local_path, config, tournament, date_str, dry_run=args.dry_run)
        if not args.dry_run and drive_result["synced"]:
            item["drive_synced"] = True
            item["drive_destination"] = drive_result["destination"]
        synced_count += 1

    if not args.dry_run:
        save_json(ledger_path, ledger)

    print(json.dumps({"ok": True, "synced": synced_count, "dry_run": args.dry_run}, ensure_ascii=False))


def cmd_next_batch(args: argparse.Namespace) -> None:
    config = load_json(expand_path(args.config))
    ledger = load_ledger(expand_path(args.ledger))
    max_photos = int(args.max_photos or config.get("instagram", {}).get("max_photos_per_post", 10))
    max_photos = max(1, min(max_photos, 10))

    pending = [
        item
        for item in ledger["items"].values()
        if item.get("status") == "pending"
        and (not args.tournament or item.get("tournament_id") == args.tournament)
        and Path(item.get("local_path", "")).exists()
    ]
    pending.sort(key=lambda item: (item.get("message_ts") or "", item.get("id") or ""))
    selected_tournament = args.tournament or (pending[0]["tournament_id"] if pending else None)
    if selected_tournament:
        pending = [item for item in pending if item.get("tournament_id") == selected_tournament]
    batch = pending[:max_photos]

    notes = []
    for item in batch:
        note = str(item.get("message_text") or "").strip()
        if note and note not in notes:
            notes.append(note)

    result = {
        "count": len(batch),
        "ids": [item["id"] for item in batch],
        "image_paths": [item["local_path"] for item in batch],
        "notes": notes,
        "tournament_id": batch[0]["tournament_id"] if batch else args.tournament,
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_build_caption(args: argparse.Namespace) -> None:
    config = load_json(expand_path(args.config))
    tournament = find_tournament_by_id(config, args.tournament)

    notes: list[str] = []
    if args.note:
        notes.append(args.note.strip())
    if args.batch_json and args.include_slack_notes:
        batch_data = json.loads(args.batch_json)
        for note in batch_data.get("notes", []):
            cleaned = str(note).strip()
            if cleaned and cleaned not in notes:
                notes.append(cleaned)

    default_tags = list(config.get("instagram", {}).get("default_hashtags", []))
    tournament_tags = list(tournament.get("hashtags", []))
    all_tags: list[str] = []
    for tag in default_tags + tournament_tags:
        normalized = tag if tag.startswith("#") else f"#{tag}"
        if normalized not in all_tags:
            all_tags.append(normalized)

    location = tournament.get("location", "")
    header = f"【{tournament['name']}】"
    if location:
        header += f"（{location}）"

    lines = [
        header,
        "",
        "本日もCURE（JPSA公認医療チーム）の医師・看護師メンバーが現地で帯同し、プロサーファーと大会運営を医療の力でサポートしています。",
    ]
    if notes:
        lines.append("")
        lines.append("現地メンバーより：")
        for note in notes[:3]:
            lines.append(f"・{note}")

    lines.extend(
        [
            "",
            "大会を支えてくださる選手・運営スタッフ・帯同メンバーの皆さま、ありがとうございます！",
            "",
            " ".join(all_tags),
        ]
    )
    print("\n".join(lines))


def cmd_mark_posted(args: argparse.Namespace) -> None:
    ledger_path = expand_path(args.ledger)
    ledger = load_ledger(ledger_path)
    ids = [item.strip() for item in args.ids.split(",") if item.strip()]
    updated = 0
    now_iso = dt.datetime.now(JST).isoformat()
    for item_id in ids:
        if item_id not in ledger["items"]:
            raise SystemExit(f"Item id '{item_id}' not found in ledger")
        ledger["items"][item_id]["status"] = "posted"
        ledger["items"][item_id]["posted_at"] = now_iso
        if args.post_url:
            ledger["items"][item_id]["instagram_post_url"] = args.post_url
        updated += 1
    save_json(ledger_path, ledger)
    print(json.dumps({"ok": True, "updated": updated}, ensure_ascii=False))


def cmd_status(args: argparse.Namespace) -> None:
    ledger = load_ledger(expand_path(args.ledger))
    items = list(ledger["items"].values())
    counts = {"pending": 0, "posted": 0, "skipped": 0, "drive_synced": 0}
    for item in items:
        status = item.get("status", "pending")
        if status in counts:
            counts[status] += 1
        if item.get("drive_synced"):
            counts["drive_synced"] += 1
    print(json.dumps({"total": len(items), **counts}, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CURE Slack -> Google Drive -> Instagram pipeline CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init-config", help="Write example config.json")
    p_init.add_argument("--output", required=True)
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=cmd_init_config)

    p_sched = sub.add_parser("check-schedule", help="Check if target date is inside any tournament window")
    p_sched.add_argument("--config", required=True)
    p_sched.add_argument("--date", help="YYYY-MM-DD (default: today JST)")
    p_sched.set_defaults(func=cmd_check_schedule)

    p_fetch = sub.add_parser("fetch-slack", help="Fetch new photos from Slack and sync to Google Drive")
    p_fetch.add_argument("--config", required=True)
    p_fetch.add_argument("--ledger", required=True)
    p_fetch.add_argument("--tournament", help="Override tournament id")
    p_fetch.add_argument("--channel", help="Override Slack channel id")
    p_fetch.add_argument("--date", help="YYYY-MM-DD (default: today JST)")
    p_fetch.add_argument("--lookback-hours", type=int)
    p_fetch.add_argument("--no-drive-sync", action="store_true")
    p_fetch.add_argument("--dry-run", action="store_true")
    p_fetch.set_defaults(func=cmd_fetch_slack)

    p_sync = sub.add_parser("sync-drive", help="Sync unsynced local photos to Google Drive")
    p_sync.add_argument("--config", required=True)
    p_sync.add_argument("--ledger", required=True)
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.set_defaults(func=cmd_sync_drive)

    p_batch = sub.add_parser("next-batch", help="Select next unposted photo batch (up to 10 photos)")
    p_batch.add_argument("--config", required=True)
    p_batch.add_argument("--ledger", required=True)
    p_batch.add_argument("--tournament")
    p_batch.add_argument("--max-photos", type=int)
    p_batch.set_defaults(func=cmd_next_batch)

    p_cap = sub.add_parser("build-caption", help="Generate CURE Instagram caption")
    p_cap.add_argument("--config", required=True)
    p_cap.add_argument("--tournament", required=True)
    p_cap.add_argument("--note")
    p_cap.add_argument("--batch-json")
    p_cap.add_argument(
        "--include-slack-notes",
        action="store_true",
        help="Opt-in to include raw Slack message notes from --batch-json (off by default to protect medical privacy)",
    )
    p_cap.set_defaults(func=cmd_build_caption)

    p_mark = sub.add_parser("mark-posted", help="Mark photo ids as posted in ledger")
    p_mark.add_argument("--ledger", required=True)
    p_mark.add_argument("--ids", required=True, help="Comma-separated Slack file ids")
    p_mark.add_argument("--post-url")
    p_mark.set_defaults(func=cmd_mark_posted)

    p_stat = sub.add_parser("status", help="Show ledger summary counts")
    p_stat.add_argument("--ledger", required=True)
    p_stat.set_defaults(func=cmd_status)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
