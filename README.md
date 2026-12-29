# aliaslist

サービスごとに使い分けているメールアドレスを管理する、小さなWebアプリです。

- サービス名・メールアドレス・メモを登録、編集、削除、検索できます
- 新規登録時、`<UUID v4>@<ドメイン>` 形式の新規メールアドレス候補を自動でサジェストします
  （再生成、コピーも可能です。既存アドレスの手入力もできます）
- 同じメールアドレスの二重登録は防止します
- 削除時はメールアドレスの入力による確認を求めます（削除すると復元できません）
- データはYAMLファイル1つ（`data/data.yaml`）に保存します。手で編集、バックアップできます

## 運用（Docker Compose）

```sh
cp .env.example .env   # EMAIL_DOMAIN などを編集する
docker compose up -d --build
```

ブラウザで `http://<ホスト>:8080/` を開きます。

停止は `docker compose down`、ログは `docker compose logs -f` です。
データは `./data/data.yaml` に残るため、コンテナを作り直しても消えません。

### 設定（.env）

| 変数 | 既定値 | 説明 |
| --- | --- | --- |
| `EMAIL_DOMAIN` | `example.com` | 新規候補のドメイン。変更する場合は `.env` を編集して `docker compose up -d` で再作成してください |
| `BASE_PATH` | 空 | サブパス配下に置く場合のベースパス（例: `/aliaslist`）。空ならルート |
| `DATA_FILE` | `/data/data.yaml` | データYAMLのパス（コンテナ内、`/data` 配下） |

リバースプロキシのサブパス配下に置く場合は、`BASE_PATH=/aliaslist` のように
設定し、プロキシ側ではパスを書き換えずにそのまま転送してください
（例: nginx の `location /aliaslist/ { proxy_pass http://127.0.0.1:8080; }`）。
`/healthz` はベースパスの有無にかかわらず常にルートで応答します。

データファイルのパスを変える場合は、`.env` の `DATA_FILE`（コンテナ内の
パス、`/data` 配下）を設定してください。例えば
`DATA_FILE=/data/addresses.yaml` とすると、ホストの `./data/addresses.yaml`
が使われます。既存データを移す場合は、ファイルを新しい場所へコピーして
から再作成してください。ホスト側のディレクトリ自体を変える場合は、
`compose.yml` の `volumes` を編集してください。

注意: 認証はありません。LAN内の誰でも閲覧・編集できますので、
LAN外へは公開しないでください。

## 配布

イメージをビルドしてレジストリへpushする場合:

```sh
docker build -t <registry>/aliaslist:latest .
docker push <registry>/aliaslist:latest
```

レジストリを使わずファイルで渡す場合:

```sh
docker build -t aliaslist:latest .
docker save aliaslist:latest | gzip > aliaslist-image.tar.gz
# 受け取り側
gzip -dc aliaslist-image.tar.gz | docker load
```

受け取り側は、このリポジトリの `compose.yml` と `.env`（`data/` ディレクトリ）を
用意すれば、`docker compose up -d` で運用できます。
その際 `compose.yml` の `build: .` は不要です（`image:` のみで起動します）。

## データ形式

`data/data.yaml`:

```yaml
entries:
- id: 0f8fad5b-d9cb-469f-a165-70867728950e
  service: Example Service
  email: 9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d@example.com
  memo: 登録時に使ったアドレス
  created_at: '2026-12-29T04:20:00Z'
  updated_at: '2026-12-29T04:20:00Z'
```

書き込みは一時ファイル経由の原子的な置換で行い、ファイル権限は `600` です。
手で編集する場合は、コンテナを停止してから編集してください
（起動中はアプリが保持する内容で上書きされます）。

## 開発

Dockerなしで直接起動する場合（Python 3.12以降）:

```sh
pip install -r requirements.txt
DATA_FILE=./data/data.yaml EMAIL_DOMAIN=example.com python app.py
```

テスト:

```sh
python -m unittest discover -s tests -v
```

## API

| メソッド | パス | 説明 |
| --- | --- | --- |
| GET | `/api/entries?q=<検索語>` | 一覧（更新日時の新しい順） |
| POST | `/api/entries` | 登録 `{service, email, memo}` |
| PUT | `/api/entries/<id>` | 更新 |
| DELETE | `/api/entries/<id>` | 削除 |
| GET | `/api/suggestion` | 新規候補 `<UUID v4>@<ドメイン>` |
| GET | `/healthz` | ヘルスチェック |
