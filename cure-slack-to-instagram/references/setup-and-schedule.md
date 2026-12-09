# 導入・定期実行セットアップガイド

## 1. 運用開始前に鈴木さん・本山さんへ確認する項目

実装済みスキルを本番稼働させる前に、以下を確定して `config.json` へ反映する。

1. **Slack**: 対象チャンネル ID（例: `C0123456789`）と、Bot をそのチャンネルへ招待すること
2. **Google Drive**: 格納先の親フォルダ（Google Drive for Desktop のローカルパス、または `rclone` のリモート先 `gdrive:CURE/大会写真`）
3. **大会期間一覧**: 大会名・開始日・終了日・会場・ハッシュタグの一覧（`config.json` の `tournaments` へ登録）
4. **Instagram 新アカウント**: ブラウザで初回ログインするアカウント情報（※パスワードはリポジトリに書かず、実行マシンのブラウザへ手動ログインしてセッション保持する）
5. **投稿承認ルール**: 大会期間中は完全自動公開（`--publish`）にするか、初回だけプレビュー確認後に公開するか、投稿頻度（例: 2時間ごと / 1日3回など）

## 2. Slack Bot Token の準備

1. Slack App に以下の Bot Token Scopes を付与してチャンネルへ招待する:
   - `channels:history`（パブリックチャンネルの場合）または `groups:history`（プライベートチャンネルの場合）
   - `files:read`
2. 実行環境の環境変数へ設定する（リポジトリには絶対に保存しない）:

```bash
export SLACK_BOT_TOKEN="xoxb-your-bot-token"
```

## 3. Google Drive 自動格納の設定（2方式から選択）

### 方式A: Google Drive for Desktop ローカル同期フォルダ（推奨・API申請不要）

Google Drive for Desktop が入っている Mac/Windows なら、`config.json` の `google_drive.mode` を `"local_sync"` にし、`local_sync_dir` に同期フォルダを指定するだけで自動アップロードされる。

例（macOS）:
```text
~/Library/CloudStorage/GoogleDrive-your-account@example.com/マイドライブ/CURE_大会写真
```

### 方式B: `rclone` を使う場合（サーバー・ヘッドレス環境向け）

1. `rclone config` で Google Drive リモート（例: `gdrive`）を作成する。
2. `config.json` の `google_drive.mode` を `"rclone"`、`rclone_remote` を `"gdrive:CURE_大会写真"` に設定する。

## 4. Instagram ブラウザ接続の準備

独自 MCP / Meta アプリ審査を回避し、実ブラウザ操作で投稿する。

### 前提パッケージ（Playwright）

```bash
npm install -g playwright
# もしくはローカル作業ディレクトリで:
npm install playwright
```

### 接続パターンA: ログイン済み Chrome に CDP 接続（推奨）

普段使う Chrome をリモートデバッグポート付きで起動し、Instagram 新アカウントへ手動ログインしておく。

```bash
# macOS の例
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
  --remote-debugging-port=9222 \
  --user-data-dir="$HOME/.cure-instagram/chrome-profile"
```

ブラウザが開いたら `https://www.instagram.com/` で CURE 新アカウントにログインする（2FA含む）。
以降は `--cdp-url http://127.0.0.1:9222` で自動操作できる。

### 接続パターンB: Playwright 永続プロファイルで起動

```bash
# 初回のみ手動ログイン用ウィンドウを開く
node scripts/instagram_browser_post.mjs \
  --user-data-dir "$HOME/.cure-instagram/pw-profile" \
  --login-only
```

ログイン完了後にブラウザを閉じれば、次回以降は同じ `--user-data-dir` でセッションを引き継げる。

## 5. 大会期間中の定期実行（macOS `launchd` / `cron` 例）

大会期間外は `check-schedule` が `active: false` を返すため、毎日・毎時間回しておいても大会期間中だけ動作する。

```bash
#!/usr/bin/env bash
set -euo pipefail

SKILL_DIR="$HOME/.agents/skills/cure-slack-to-instagram"
CONFIG="$HOME/.cure-instagram/config.json"
LEDGER="$HOME/.cure-instagram/ledger.json"

# 1. 大会期間判定（期間外なら終了）
SCHEDULE_JSON=$(python3 "$SKILL_DIR/scripts/cure_pipeline.py" check-schedule --config "$CONFIG")
ACTIVE=$(printf '%s' "$SCHEDULE_JSON" | python3 -c "import sys,json; print('1' if json.load(sys.stdin)['active'] else '0')")
if [ "$ACTIVE" != "1" ]; then
  exit 0
fi

TOURNAMENT_ID=$(printf '%s' "$SCHEDULE_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)['tournament']['id'])")

# 2. Slackから取得＋Google Driveへ格納
python3 "$SKILL_DIR/scripts/cure_pipeline.py" fetch-slack --config "$CONFIG" --ledger "$LEDGER"

# 3. 未投稿バッチを取得
BATCH_JSON=$(python3 "$SKILL_DIR/scripts/cure_pipeline.py" next-batch --config "$CONFIG" --ledger "$LEDGER" --tournament "$TOURNAMENT_ID")
COUNT=$(printf '%s' "$BATCH_JSON" | python3 -c "import sys,json; print(json.load(sys.stdin)['count'])")
if [ "$COUNT" = "0" ]; then
  exit 0
fi

# 4. キャプション生成（医療プライバシー保護のため、Slackの生メモは既定では転載しない）
CAPTION_FILE=$(mktemp)
python3 "$SKILL_DIR/scripts/cure_pipeline.py" build-caption \
  --config "$CONFIG" \
  --tournament "$TOURNAMENT_ID" > "$CAPTION_FILE"

# 5. 画像パス・ID・期待アカウントを取り出す
IMAGES=()
while IFS= read -r line; do
  IMAGES+=("$line")
done < <(printf '%s' "$BATCH_JSON" | python3 -c "import sys,json; [print(p) for p in json.load(sys.stdin)['image_paths']]")

IDS=$(printf '%s' "$BATCH_JSON" | python3 -c "import sys,json; print(','.join(json.load(sys.stdin)['ids']))")
EXPECTED_ACCOUNT=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1]))['instagram']['account_handle'])" "$CONFIG")

# 6. ブラウザ操作（既定はシェア直前で停止してプレビュースクショ保存）
#    公開許可済み写真のみの専用チャンネルで運用承認が取れた場合のみ CURE_AUTO_PUBLISH=1 を設定する
PUBLISH_ARGS=()
if [ "${CURE_AUTO_PUBLISH:-0}" = "1" ]; then
  PUBLISH_ARGS+=(--publish)
fi

node "$SKILL_DIR/scripts/instagram_browser_post.mjs" \
  --cdp-url http://127.0.0.1:9222 \
  --expected-account "$EXPECTED_ACCOUNT" \
  --images "${IMAGES[@]}" \
  --caption-file "$CAPTION_FILE" \
  --screenshot-dir "$HOME/.cure-instagram/screenshots" \
  ${PUBLISH_ARGS[@]+"${PUBLISH_ARGS[@]}"}

# 7. 実際に公開したときだけ台帳を投稿済みに更新
if [ "${CURE_AUTO_PUBLISH:-0}" = "1" ]; then
  python3 "$SKILL_DIR/scripts/cure_pipeline.py" mark-posted --ledger "$LEDGER" --ids "$IDS"
fi
rm -f "$CAPTION_FILE"
```
