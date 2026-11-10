# 実験ポータルの公開手順

## 1. Supabase

1. Supabaseで研究用プロジェクトを作成する。
2. SQL Editorで `supabase_schema.sql` を実行する。
3. Project URLと`service_role`キーを確認する。
4. `service_role`キーは参加者やGitHubへ公開しない。

## 2. GitHub

1. このフォルダを研究用のprivateリポジトリへ登録する。
2. `.streamlit/secrets.toml`と各記録フォルダがコミット対象外であることを確認する。
3. ソースコードと問題データをpushする。

## 3. Streamlit Community Cloud

1. `share.streamlit.io`へGitHubアカウントでログインする。
2. `Create app`から研究用リポジトリを選択する。
3. Main file pathに`experiment_portal.py`を指定する。
4. Advanced settingsのSecretsへ次を設定する。

```toml
GEMINI_API_KEY = "実際のGemini APIキー"
SUPABASE_URL = "https://プロジェクトID.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "実際のservice_roleキー"
```

5. Deploy後に発行された`https://...streamlit.app`を研究者自身で通し実行する。
6. Supabaseの`experiment_records`へ記録が保存されたことを確認してから参加者へDMする。

## 4. 参加者へ送る内容

- 実験説明・同意文書
- 公開URL
- 個別の参加者ID
- 推奨ブラウザと所要時間
- 通信切断時は同じURL・参加者IDで再開すること

