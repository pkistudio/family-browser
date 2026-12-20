# ビルド、検証、リリースの運用ガイド

## 一括実行

[Actions → Family](https://github.com/pkistudio/family-browser/actions/workflows/family.yml) で **Run workflow** を開き、ブランチ `main` を選びます。`products` は `all` または `01,05,06` のように空白なし、重複なしの昇順で指定します。`verify`、`test`、`build` では `bump` を使いません。`rehearse` は `patch`、`minor`、`major` のいずれかを一時コピーで試せます。

各製品の `main` をコミット単位で固定してから、対象ごとに独立した runner を起動します。変更を検出した場合は停止します。結果は実行画面の **Summary** と **Artifacts** にあります。

| 成果物 | 内容 |
|---|---|
| `family-plan` | 選択した製品、コミット、バージョン。次版準備を伴う場合は差分の SHA-256 も記録 |
| 製品ごとの `site/` | ブラウザ向けの生成物 |
| `pkistudio-*.tgz` | `npm pack` で作成し SHA-512 を検査した検証用パッケージ |
| `result.json` | 実行モード、元のコミット、バージョン、パッケージの integrity |

Cloud と GitHub Actions で配布物を再現できるよう、一時コピー内で npm に含まれる通常ファイルは 0644、実行ファイルは 0755 に揃えます。作業中のリポジトリの権限は変更しません。

`test` は製品の配布物を保存しません。`release` の検証用成果物は候補版です。実際の配布物は各製品のワークフローがマージ後のコミットから生成します。

## 実行例

```sh
npm run bootstrap
npm run build -- --products 01,04
npm test -- --products 02,03
npm run verify -- --remote
npm run rehearse -- --products 05,06 --bump patch --browser web
npm run status
npm run portal
```

- `bootstrap` は兄弟フォルダに不足する Git リポジトリだけを取得します。別の親フォルダを指定する場合は `--workspace /path/to/workspace` を使います。既存のリポジトリは origin を確認して維持します。
- 既定の検証はローカル HEAD の一時コピーを使います。`--remote` はその時点の GitHub `main` を取得します。検証先の変更は破棄し、生成物だけを `out/` に保存します。
- ローカルは既定でブラウザテストを省略します。`--browser web` は HTTP の Chromium テストを追加し、`--browser full` は ASN.1 Radar の `file://` テストも実行します。システムの Chromium または `CHROMIUM_PATH` を使えます。ローカルファイルの表示制限がある環境では `web` を使います。GitHub Actions の検証では `full` を使います。
- `npm run status -- --strict` はいずれかの製品が不一致なら終了コード 1 を返します。`npm run portal` は `out/portal/` に静的な一覧を出力します。公開状況の照合には GitHub CLI で対象リポジトリを読み取れることが必要です。

| 対象 | 検証の主な内容 |
|---|---|
| 01 | Node.js テスト、構文、静的サイト、パッケージ |
| 02〜04 | 単体テスト、TypeScript、Vite、Chromium、パッケージ |
| 05 | Node.js テスト、パッケージ利用テスト、構文、オフライン監査、Pages 生成 |
| 06 | 型、ビルド、単体テスト、CSP、パッケージ利用テスト、Chromium、単体 HTML |

## 公開を伴う操作

[初期設定](setup.md) の `access` と `rehearse` を先に確認します。製品ごとの変更を `main` に取り込んだ後、公開する対象だけを選びます。管理側はバージョン関連ファイルと ASN.1 Resolver のリリースノートだけを更新します。製品間の依存バージョンは各製品の指定を維持します。

**以下を実行すると公開されます。** 例えば 05 と 06 のパッチ公開では、[Actions → Family](https://github.com/pkistudio/family-browser/actions/workflows/family.yml) の **Run workflow** に次の値を入力します。

| 項目 | 値 |
|---|---|
| Branch | `main` |
| operation | `release` |
| products | `05,06` |
| bump | `patch` |
| confirmation | `RELEASE 05,06 patch` |

全製品を選ぶ場合は `products` が `all`、確認文が `RELEASE all patch` です。確認文は選択した製品の Issue と PR の作成、マージ、Pages、GitHub Release、npm の公開をまとめて承認します。実行権限のある人が公開を依頼されたときにだけ使用してください。

1. 全対象の `main` と予定差分を固定します。次版を一時コピーで準備してテストし、01〜05 は各製品の版準備スクリプト、06 は `npm version` の結果と照合します。
2. 独立したジョブで OIDC を使い、選んだ製品だけに有効な GitHub App トークンを発行します。製品側のプログラムやテスト成果物をこのジョブで実行しません。
3. 全対象について版の重複、未完了の公開、公開済みコミットとの関係、既存 PR と Issue、ワークフロー、変更差分を確認します。
4. 製品ごとに Issue と専用ブランチ、コミット、`Closes #番号` 付き Draft PR を作成します。全対象の PR チェックが通るまでマージしません。
5. 製品番号順にコミットを再確認してから PR を Ready にし、squash merge します。各製品の `npm-publish.yml` が Pages、GitHub Release、npm Trusted Publishing を実行します。
6. マージした SHA の CI、Pages のデプロイ、GitHub Release のタグと配布物の有無、npm の latest、出所情報のワークフロー・コミット・SHA-512 が一致すると次に進みます。全対象が完了するとポータルを更新します。

## Cloud または端末からの公開

GitHub App を設定する前でも、各製品への書き込み権限を持つ正規の GitHub CLI セッションで同じ制御処理を利用できます。信頼できる専用環境で使います。通常の GitHub Actions の `GITHUB_TOKEN` は他リポジトリの操作に使用できません。`gh api repos/pkistudio/dereditor` 等で接続を確認してください。チャットにトークンや秘密鍵を貼らないでください。

```sh
npm run plan -- --products 05,06 --bump patch
npm run access -- --products 05,06 --bump patch
```

ここまでの操作は読み取り専用です。`out/plan.json` を確認し、実際に2製品を公開する承認がある場合のみ `npm run release -- --products 05,06 --bump patch --confirm "RELEASE 05,06 patch"` を実行します。CLI は固定した revision で再リハーサルを行います。公開後に [Actions → Portal](https://github.com/pkistudio/family-browser/actions/workflows/portal.yml) からポータルを更新してください。

## 停止した場合

6リポジトリの公開は一括で取り消せません。失敗時はその時点で停止し、公開済みの版、既存の Issue や PR を維持します。同じ実行の **Re-run all jobs** による再公開は拒否します。

- **準備や権限の失敗**　原因を解消し、新しい `access` と `rehearse` を実行します。
- **PR 作成後の失敗**　Summary に記録された既存の Issue と PR を確認します。保護ルールの承認や失敗したテストを解決し、対象の PR を確認・マージするか、取り下げを判断します。重複 PR を作成しません。
- **マージ後の失敗**　該当製品の Actions を確認します。Pages や GitHub Release の復旧はその製品の既存手順に従います。GitHub Release まで完了して npm だけ未公開の場合は `npm-publish.yml` を `main` で実行し、`version` に既存の版、`authentication` に `trusted`、`confirmation` に `NPM_RELEASE` を指定します。新しい版を採番しません。
- **復旧後**　`npm run status -- --strict` で照合します。未処理の製品について既存 PR の有無を確認し、必要な製品だけ選び直します。コントローラの制限時間は50分です。公開が進行中の場合は各製品の実行結果を先に確認してください。

## 公開ポータル

[ポータル](https://pkistudio.github.io/family-browser/) は確認日時点の公開情報を表示します。Family Browser の `main` 更新時と一括リリース成功時に更新し、単独の製品リリース後は [Actions → Portal → Run workflow](https://github.com/pkistudio/family-browser/actions/workflows/portal.yml) から更新できます。公開中の4ファイルとビルド済みファイルの SHA-256 を照合します。

Pages は直近のデプロイ結果、Release は安定版タグの参照先、npm は latest とレジストリが返す SLSA 出所情報を確認します。出所情報の比較は署名の独立検証を含みません。`main` に未公開の変更が入った場合も不一致になります。詳細は [status.json](https://pkistudio.github.io/family-browser/status.json) にあります。
