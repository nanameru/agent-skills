---
name: cure-slack-to-instagram
description: "CURE（JPSA公認医療チーム）の大会当日にSlackへ投稿された写真をGoogle Driveへ自動格納し、大会期間中に定期実行してInstagramへブラウザ操作で自動投稿するスキル。独自のInstagram MCP申請を使わず、ログイン済みChrome（CDP）またはPlaywright永続プロファイルで安全に投稿する。Trigger on CURE, CUREインスタ, JPSA, SlackからInstagram, 大会写真をインスタ投稿, cure-slack-to-instagram."
metadata:
  short-description: CURE向けSlack写真取得→Google Drive格納→Instagramブラウザ自動投稿スキル
---

# CURE Slack → Google Drive → Instagram 自動投稿スキル

JPSA公認医療チーム **CURE**（`https://cure-jpsa.com/`）の大会帯同時に、現地参加メンバー（登録医師・看護師）が Slack へ投稿した当日写真を Google Drive へ自動格納し、大会期間中に定期実行して Instagram へブラウザ操作で投稿するためのスキル。

独自の Instagram API / MCP 申請は不要で、ログイン済みブラウザ操作によって即導入できる。

## 全体フロー

1. **大会期間チェック** (`check-schedule`):
   `tournaments` 一覧と現在日付（JST）を照合し、開催中の大会を特定する。期間外は安全にスキップする。
2. **Slack 写真取得** (`fetch-slack`):
   指定 Slack チャンネルの履歴から未処理の画像ファイル（JPEG / PNG / WebP / HEIC 等）と投稿メモを取得し、台帳（`ledger.json`）で重複排除する。
3. **Google Drive 自動格納** (`sync-drive` または `fetch-slack` 内で同時実行):
   取得した写真を `<Driveルート>/<大会フォルダ>/<YYYY-MM-DD>/` へ自動保存する。
   - **方法A（最速・API申請不要）**: Google Drive for Desktop のローカル同期フォルダへコピー
   - **方法B**: `rclone copy` でリモート Google Drive へアップロード
4. **キャプション作成** (`build-caption`):
   `references/cure-brand-guide.md` に沿って、参加医師・看護師のエンゲージメント向上と CURE 認知拡大に合う投稿文・ハッシュタグを生成する。
5. **Instagram ブラウザ操作投稿** (`instagram_browser_post.mjs`):
   ログイン済み Chrome（CDP接続）または永続プロファイル（Playwright）で `https://www.instagram.com/` を開き、画像アップロード→トリミング→キャプション入力を実行する。
   - **安全ゲート**: デフォルトは「シェア」直前で停止してプレビュースクショを保存する。実際に公開するときのみ `--publish` を付ける。
6. **台帳更新** (`mark-posted`):
   投稿完了した写真IDを `posted` に更新し、二重投稿を防ぐ。

## クイックスタート

```bash
# 1. 設定ファイルのひな形を作成
python3 scripts/cure_pipeline.py init-config --output ~/.cure-instagram/config.json

# 2. 今日が大会期間内か確認
python3 scripts/cure_pipeline.py check-schedule --config ~/.cure-instagram/config.json

# 3. Slackから未取得の写真を取得し、Google Driveへ自動格納
export SLACK_BOT_TOKEN="xoxb-..."
python3 scripts/cure_pipeline.py fetch-slack \
  --config ~/.cure-instagram/config.json \
  --ledger ~/.cure-instagram/ledger.json

# 4. 未投稿バッチ（最大10枚）とキャプションを確認
python3 scripts/cure_pipeline.py next-batch \
  --config ~/.cure-instagram/config.json \
  --ledger ~/.cure-instagram/ledger.json

python3 scripts/cure_pipeline.py build-caption \
  --config ~/.cure-instagram/config.json \
  --tournament <tournament_id>

# 5. Instagramへブラウザ操作で下書き確認（デフォルトはシェア直前で停止）
node scripts/instagram_browser_post.mjs \
  --cdp-url http://127.0.0.1:9222 \
  --expected-account @cure_new_account \
  --images /path/to/photo1.jpg /path/to/photo2.jpg \
  --caption-file /tmp/caption.txt \
  --screenshot-dir ~/.cure-instagram/screenshots

# 6. 実際に公開する場合のみ --publish を付与（--expected-account 必須）
node scripts/instagram_browser_post.mjs \
  --cdp-url http://127.0.0.1:9222 \
  --expected-account @cure_new_account \
  --images /path/to/photo1.jpg \
  --caption-file /tmp/caption.txt \
  --screenshot-dir ~/.cure-instagram/screenshots \
  --publish

# 7. 投稿済みとして台帳を更新
python3 scripts/cure_pipeline.py mark-posted \
  --ledger ~/.cure-instagram/ledger.json \
  --ids F0123456789
```

（`scripts/` と `references/` はこのスキルフォルダからの相対パスで解決する。）

## 定期実行の運用ルール（大会期間中）

大会期間中は、cron / macOS `launchd` / Devin Automation 等で定期実行する（例: 60分〜120分おき）。
詳細は `references/setup-and-schedule.md` を参照。

定期実行の標準ステップ:
1. `check-schedule` が `active: true` のときだけ続行する（期間外は終了コード 0 で何もしない）。
2. `fetch-slack` で新着写真を取得し、Google Drive へ格納する。
3. `next-batch` に未投稿写真が 1 枚以上あれば、キャプションを生成して `instagram_browser_post.mjs` を実行する。
4. ブラウザ投稿が成功したら `mark-posted` で台帳を更新し、実行証跡（スクショ・ログ）を残す。

## 安全・プライバシー原則

- **認証情報をスキルやリポジトリに書かない**: `SLACK_BOT_TOKEN` は環境変数で渡し、Instagram のログイン状態はブラウザの永続プロファイルまたはログイン済み Chrome セッションで保持する（パスワード・2FAコードをファイルやコマンド引数へ保存しない）。
- **医療プライバシー・肖像権の確認**: 処置中の選手や患者が特定できる写真・傷病の詳細が写り込んだ写真は自動投稿から除外する（チェック基準は `references/cure-brand-guide.md`）。
- **初回・新アカウント切替時は必ず下書き確認**: `--publish` なしで実行し、プレビュースクショを確認してから本番自動投稿を有効化する。
- **ログイン切れ時は自動突破しない**: 2FA・CAPTCHA・再ログイン画面が出た場合は処理を安全停止し、担当者へ手動ログインを依頼する。

## 参照ファイル

- `references/cure-brand-guide.md` — CUREの理念、キャプション構成、ハッシュタグ、医療プライバシーチェックリスト
- `references/setup-and-schedule.md` — Slack / Google Drive / Instagramブラウザ接続 / 大会期間一覧 / 定期実行の導入手順と初回ヒアリング項目
- `references/config.example.json` — 大会期間一覧を含む設定ファイル見本
