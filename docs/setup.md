# 初期設定

## Codex Cloud

1. Codex の **Settings → Codex Cloud → Environments** から新しい環境を作成します。表示名は `PkiStudio Family Browser`、起点は `pkistudio/family-browser` の `main`、フォルダは `family-browser` です。
2. 複数のリポジトリを登録する場合は、同じ組織の `managedrules`、`dereditor`、`x509gadgets`、`keygadgets`、`derbuilder`、`asn1resolver`、`asn1radar` を各 `main`、同名の兄弟フォルダに置きます。起点の1本だけでも動作します。
3. Node.js 24、npm、Python 3.11 以上、Git、GitHub CLI を利用できる環境を使います。公開リポジトリの取得と npm のインストールには `github.com` と `registry.npmjs.org`、公開状況の照合には `api.github.com` へのアクセスが必要です。パッケージマネージャー用のネットワークと GitHub 連携を確認してください。
4. 起点の1本だけなら、新しい作業環境で次を実行します。セットアップスクリプトを指定できる場合も同じ内容を使えます。既存環境を変更する場合は保存先を確認し、今後のチャット用に保存します。

```sh
cd /workspace/family-browser
npm run bootstrap
npm run test:hub
```

`npm run verify -- --remote` は他のリポジトリを登録せずに GitHub の最新 `main` を直接検証できます。Cloud に npm トークンや GitHub App の秘密鍵を保存する必要はありません。

## GitHub Pages

[Settings → Pages](https://github.com/pkistudio/family-browser/settings/pages) の **Build and deployment → Source** で **GitHub Actions** を選択します。テンプレートの追加は不要です。`github-pages` のデプロイ先ブランチは `main` にします。ポータルには静的ファイル4点だけを配布します。

## GitHub App

GitHub Actions の通常の `GITHUB_TOKEN` はリポジトリごとに発行されます。6製品の Issue、ブランチ、PR、マージを扱うため、組織所有の非公開 GitHub App と GitHub Actions の OIDC 連携を設定します。管理操作は GitHub 上で行います。

### 1. 公開用 Environment

[Settings → Environments](https://github.com/pkistudio/family-browser/settings/environments) で **New environment → family-release → Configure environment** を選択します。**Deployment branches and tags** は **Selected branches and tags** とし、**Add deployment branch or tag rule → Branch → main → Add rule** でブランチを1本だけ許可します。タグは追加しません。

### 2. App の登録とインストール

組織の所有者または GitHub App 管理者が [New GitHub App](https://github.com/organizations/pkistudio/settings/apps/new) を開きます。

| 項目 | 設定値 |
|---|---|
| GitHub App name | `pkistudio-family-release`（重複時は固有名を指定） |
| Homepage URL | `https://github.com/pkistudio/family-browser` |
| Callback URL / Setup URL | 空欄 |
| Webhook → Active | オフ |
| Repository permissions → Actions / Deployments | 両方とも **Read-only** |
| Repository permissions → Contents / Issues / Pull requests | 3項目とも **Read and write** |
| Metadata | **Read-only**（自動） |
| その他の権限、イベント購読 | なし |
| Where can this GitHub App be installed? | **Only on this account** |

**Create GitHub App → Install App → pkistudio → Only select repositories** で次の6本を選び、**Install** を押します。`family-browser` と `managedrules` は追加しません。

- `dereditor`、`x509gadgets`、`keygadgets`
- `derbuilder`、`asn1resolver`、`asn1radar`

### 3. Workload federation

[組織の GitHub Apps](https://github.com/organizations/pkistudio/settings/apps) から対象 App の **Edit → Credentials → Workload federation → New policy** を開きます。GitHub App を組織所有の非公開 App として登録していることを確認します。

| 項目 | 設定値 |
|---|---|
| Name | `family-release-main` |
| Issuer | GitHub Actions の既定値 `https://token.actions.githubusercontent.com` |
| Repository | `pkistudio/family-browser` |
| Workflow file | `.github/workflows/family.yml` |
| Branch | `main` |
| Trigger events | **Selected events** の `workflow_dispatch` のみ |
| Additional claims | 標準の `environment` を選択できる場合は値に `family-release` を指定。選択できない場合は空欄 |

追加条件を指定する場合は、GitHub Actions が発行する標準の `environment` を使います。`Custom claim` で `environment-family` などの独自キーを作ると、GitHub Actions がそのキーを発行しないため認証に失敗します。

追加条件を空欄にすると、App 側ではジョブの Environment 名を照合しません。上記のリポジトリ、ワークフロー、ブランチ、イベントの4条件は維持してください。リポジトリ側でも `family-release` のデプロイを `main` のみに制限し、信頼するワークフローの変更権限を管理してください。

**Create policy** を押します。App の **General** で **Client ID**（通常 `Iv…` から始まる値）をコピーします。数値の App ID と区別してください。

[Settings → Environments](https://github.com/pkistudio/family-browser/settings/environments) → **family-release → Environment variables → Add variable** で、Name に `FAMILY_APP_CLIENT_ID`、Value に Client ID を入れます。秘密鍵、PAT、npm トークンは使いません。

### 4. 公開を伴わない接続テスト

[Actions → Family → Run workflow](https://github.com/pkistudio/family-browser/actions/workflows/family.yml) で `main`、`access`、`all`、`patch`、確認欄は空欄として実行します。6本の読み取りと公開前検査が成功し、Summary に `Read-only preflight complete` と表示されることを確認します。書き込みは実行しません。

- `Configure FAMILY_APP_CLIENT_ID` が出たら、`family-release` の **Environment variables** に登録した名前と値を確認します。
- `401 Federated credential authentication failed` が出たら、Client ID、policy のリポジトリ・ファイルパス・ブランチ・イベントと追加条件を確認します。ポリシー内の全条件が一致する必要があります。設定を保存してから `access` を新しく実行します。
- `access` を `products` = `01,06` で実行すると、App が取得するトークンの対象をその2製品だけに絞れることも確認できます。
- 権限が足りない場合は、App の **Permissions & events** を見直し、組織側で権限変更を承認します。
- 保護ルールや必須レビューがある場合は、そのルールに従います。App への管理者権限や保護のバイパス権限は不要です。
- 信頼する `main` の変更者を絞り、GitHub の Rulesets でレビューを要求することを推奨します。運用に応じて `family-release` に承認者を指定できます。

各製品は既存の `npm` Environment と npm Trusted Publishing を継続利用します。`family-browser` に npm パッケージはありません。

[GitHub 公式の Workload federation 設定](https://docs.github.com/en/apps/creating-github-apps/registering-a-github-app/creating-a-workload-federation-policy-for-a-github-app) · [運用ガイド](usage.md)
