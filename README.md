# ChuniSupport Discord Ranking Bot

ChuniSupportのプレイ記録を使って、Discordサーバー内の登録メンバーで楽曲・譜面ごとのスコアを比較するBotです。

**セルフホスト用のソースコードです。作者による常設Botの提供はありません。** 利用する方は、自分のDiscord BotとChuniSupport APIトークンを用意し、ホスティングサービス・VPS・自宅PCなどで起動してください。ホスティング環境の準備、費用、稼働管理は各自でお願いします。

## できること

| コマンド | 内容 |
| --- | --- |
| `/register username:<ユーザー名>` | DiscordアカウントにChuniSupportのユーザー名を登録 |
| `/unregister` | このサーバーでの登録を解除 |
| `/members` | このサーバーの登録メンバーを表示 |
| `/profile` | 自分の登録名を確認 |
| `/ranking song:<楽曲> difficulty:<難易度>` | 指定譜面のランキングを表示。楽曲名の入力候補あり |

- 登録とランキングはDiscordサーバーごとに独立しています。
- 対応難易度はBASIC / ADVANCED / EXPERT / MASTER / ULTIMA。省略時はMASTERです。
- ランキングは上位20件まで表示し、同点は同順位になります（例：1位・1位・3位）。
- 同一サーバー内で、同じChuniSupportユーザー名を複数人が登録することはできません。
- WORLD'S END、ランキングのページ切り替え、本人認証には対応していません。

## 必要なもの

- Python 3.11以上
- Discord Botトークンと、Botを導入できるDiscordサーバー
- ChuniSupportの `read` 権限APIトークン
- Pythonプロセスを継続して動かせる環境と、SQLiteファイルを書き込める保存先
- DiscordおよびChuniSupportへのインターネット接続

ChuniSupportのAPIトークンはBot運用者が用意します。参加者がそれぞれトークンをBotに渡す必要はありません。

## セットアップ

### 1. Discord BotとAPIトークンを用意する

1. [Discord Developer Portal](https://discord.com/developers/applications)でアプリケーションを作成し、Botトークンを取得します。
2. Botをサーバーに導入します。OAuth2スコープは `bot` と `applications.commands`、権限は「チャンネルを見る」「メッセージを送信」「埋め込みリンク」を付与してください。特権インテントは不要です。
3. ChuniSupportの設定から、自分の `read` 権限APIトークンを発行します。[認証の説明](https://docs.chunisupport.net/api/#認証)

### 2. ソースコードと依存パッケージを用意する

このリポジトリをcloneするか、GitHubの「Code → Download ZIP」で取得し、`bot.py` があるフォルダに移動します。

```bash
python -m venv .venv
```

仮想環境を有効にします。

```bash
# Linux / macOS
source .venv/bin/activate
```

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

```bash
python -m pip install -r requirements.txt
```

環境によっては、仮想環境を作る際に `python` の代わりに `python3` を使ってください。

### 3. 設定する

`.env.example` を同じフォルダに `.env` という名前でコピーし、2つのトークンを自分の値に置き換えます。実際のトークンはGitHubやチャットに貼らないでください。

| 環境変数 | 必須 | 内容 |
| --- | --- | --- |
| `DISCORD_TOKEN` | 必須 | 自分のDiscord Botトークン |
| `CHUNI_API_TOKEN` | 必須 | 自分のChuniSupport APIトークン（`read` 権限） |
| `TEST_GUILD_ID` | 任意 | 動作確認用のDiscordサーバーID。空欄または未設定ならグローバルコマンドを登録 |
| `DATABASE_PATH` | 任意 | 登録DBの保存先。未設定時は `registrations.sqlite3` |

`TEST_GUILD_ID` を設定すると、そのサーバー向けにコマンドを同期します。サーバーIDはDiscordの開発者モードを有効にし、対象サーバーのメニューからコピーできます。

ホスティングサービスの環境変数設定だけでも起動できます。その場合、`.env` の作成は不要です。**現在の実装は、両方に同じ設定があると `.env` の値を優先します。**

### 4. 起動する

`bot.py` があるフォルダで実行します。

```bash
python bot.py
```

Discordで `/register` に自分のChuniSupportユーザー名（CHUNITHMのプレイヤー名ではありません）を指定し、`/ranking` で楽曲と難易度を選んでください。

## ホスティングする場合

サービスやプランを選ぶ際は、Python 3.11以上の常駐プロセスと永続ストレージが使えることを確認してください。GitHubにアップロードするだけではBotは起動しません。

| 設定項目 | 値・設定内容 |
| --- | --- |
| 作業ディレクトリ | `bot.py` があるフォルダ |
| インストールコマンド | `python -m pip install -r requirements.txt` |
| 起動コマンド | `python bot.py` |
| 秘密情報 | サービスの環境変数設定に `DISCORD_TOKEN` と `CHUNI_API_TOKEN` を登録 |
| DB保存先 | 永続ストレージ上のパスを `DATABASE_PATH` に指定 |

- Webサーバーではなく、常駐するBotプロセスとして動かします。HTTPポートは待ち受けません。
- 自動スリープでプロセスが停止する環境では、その間Botは応答できません。
- 同じBotトークンを使うプロセスは1つで運用してください。APIキャッシュと使用回数の管理はプロセスごとです。
- `DATABASE_PATH` の親フォルダは起動前に作成し、書き込み権限を設定してください。DBファイル自体は初回起動時に作成されます。
- 再起動・再デプロイでDBが消える保存先を使うと、メンバーは再登録が必要になります。バックアップする場合はBotを停止してからDBをコピーしてください。

## データと利用上の注意

- 登録は自己申告です。本人確認は行わないため、信頼できるメンバーがいるサーバーでの利用を想定しています。
- 非公開プロフィールは、運用者のAPIトークンに参照権限がなければ取得できません。参加者には公開範囲を確認してもらってください。[公開範囲と認証](https://docs.chunisupport.net/api/#認証)
- SQLiteにはDiscordサーバーID・DiscordユーザーID・ChuniSupportユーザー名の対応を保存します。登録DBやそのバックアップを公開しないでください。
- 取得したプレイヤー情報と譜面スコアの一部はメモリに20分間キャッシュします。ChuniSupport上の更新がすぐにランキングへ反映されない場合があります。
- Bot内でAPI呼び出しを15分あたり120回に制限しています。API側の制限はトークンの権限によって異なります。同じトークンを他のアプリでも使う場合は、合計の利用量に注意してください。[APIのレート制限](https://docs.chunisupport.net/api/#レートリミット)
- 一部のユーザーの記録を取得できなかった場合は、取得できた範囲の暫定順位とエラーの説明を表示します。
- ChuniSupport APIは無料・非営利用途に限られます。有料機能・広告付きサービス・取得データの販売などには利用できません。運用前に[APIの利用条件](https://docs.chunisupport.net/api/)と[利用規約](https://docs.chunisupport.net/legal/terms/)を確認してください。

## 開発・テスト

ランキング処理のテストは、トークンや外部API接続なしで実行できます。

```bash
python -m unittest discover -s tests -v
```

| ファイル | 役割 |
| --- | --- |
| `bot.py` | Discordコマンド、API通信、登録DBの管理 |
| `ranking_core.py` | スコア抽出、順位付け、楽曲検索 |
| `requirements.txt` | Bot実行に必要なPythonパッケージ |
| `.env.example` | 設定の見本。実際のトークンは含めない |
| `tests/test_core.py` | ランキング処理の単体テスト |

`.env`、`token-*.txt`、登録DB、仮想環境、キャッシュは `.gitignore` でGit管理から除外しています。

## 参考資料

- [ChuniSupport API](https://docs.chunisupport.net/api/)
- [プレイヤー情報・プレイ記録](https://docs.chunisupport.net/api/users/)
- [楽曲・譜面データ](https://docs.chunisupport.net/api/songs/)
- [discord.py ドキュメント](https://discordpy.readthedocs.io/en/stable/)
