# PKI Studio Family Browser

[製品ポータル](https://pkistudio.github.io/family-browser/) · [Family を実行](https://github.com/pkistudio/family-browser/actions/workflows/family.yml) · [ポータルを更新](https://github.com/pkistudio/family-browser/actions/workflows/portal.yml) · [初期設定](docs/setup.md) · [運用ガイド](docs/usage.md)

PKI Studio のブラウザ製品をまとめてビルド、テスト、リリースするための入口です。6製品のソース、個別の GitHub Pages、GitHub Releases、npm の公開権限は各リポジトリで管理します。共通の配布処理は各製品から [managedrules](https://github.com/pkistudio/managedrules) を呼び出します。

| 番号 | アプリ | リポジトリ | npm |
|---|---|---|---|
| 01 | [DerEditor](https://pkistudio.github.io/dereditor/) | [dereditor](https://github.com/pkistudio/dereditor) | [@pkistudio/dereditor](https://www.npmjs.com/package/@pkistudio/dereditor) |
| 02 | [X.509 Gadgets](https://pkistudio.github.io/x509gadgets/) | [x509gadgets](https://github.com/pkistudio/x509gadgets) | [@pkistudio/x509gadgets](https://www.npmjs.com/package/@pkistudio/x509gadgets) |
| 03 | [Key Gadgets](https://pkistudio.github.io/keygadgets/) | [keygadgets](https://github.com/pkistudio/keygadgets) | [@pkistudio/keygadgets](https://www.npmjs.com/package/@pkistudio/keygadgets) |
| 04 | [DER Builder](https://pkistudio.github.io/derbuilder/) | [derbuilder](https://github.com/pkistudio/derbuilder) | [@pkistudio/derbuilder](https://www.npmjs.com/package/@pkistudio/derbuilder) |
| 05 | [ASN.1 Resolver](https://pkistudio.github.io/asn1resolver/) | [asn1resolver](https://github.com/pkistudio/asn1resolver) | [@pkistudio/asn1resolver](https://www.npmjs.com/package/@pkistudio/asn1resolver) |
| 06 | [ASN.1 Radar](https://pkistudio.github.io/asn1radar/) | [asn1radar](https://github.com/pkistudio/asn1radar) | [@pkistudio/asn1radar](https://www.npmjs.com/package/@pkistudio/asn1radar) |

## ブラウザから使う

[Actions → Family](https://github.com/pkistudio/family-browser/actions/workflows/family.yml) の **Run workflow** で `main` を選びます。対象は `all`、`06`、`01,05,06` のように指定します。

| 操作 | 実行内容 | 製品への書き込み |
|---|---|---|
| `verify`（既定） | 現行版のビルド、テスト、サイトと npm パッケージの生成 | なし |
| `test` | 単体テストとブラウザテスト。必要な製品はビルドも実施 | なし |
| `build` | サイト、npm パッケージ、検証結果の生成 | なし |
| `rehearse` | 次版を一時コピーで準備して検証 | なし |
| `access` | GitHub App で対象リポジトリの権限と公開前の条件を確認 | なし |
| `release` | 次版検証 → Issue → Draft PR → CI → マージ → Pages → GitHub Release → npm → ポータル更新 | **あり** |

`access` と `release` には [GitHub App の設定](docs/setup.md#github-app) が必要です。`release` だけが製品を変更します。対象と増分に一致する承認文を入力した手動実行に限定しています。通常の push や PR による製品リリースはありません。

## Cloud または手元で使う

Node.js 24、npm、Python 3.11 以上、Git を用意します。公開状況の取得とリリース操作には GitHub CLI も使います。Family Browser 自体には追加の npm 依存パッケージがありません。

```sh
cd /workspace/family-browser
npm run bootstrap
npm run verify
npm run verify -- --products 05,06 --remote
npm run rehearse -- --products 06 --bump patch
npm run status -- --strict
npm run portal
```

`bootstrap` は親フォルダに不足するリポジトリだけを取得します。既存の作業ツリーを保持します。ビルド対象は既定で各リポジトリのローカル HEAD、`--remote` では実行時の GitHub `main` です。未コミットの変更は含みません。成果物は `out/` に出力します。内容、ブラウザテスト、公開の復旧方法は [運用ガイド](docs/usage.md) にまとめています。

## このリポジトリの検証

```sh
npm run test:hub
npm run plan -- --products all
npm run access -- --products all
```

`test:hub` は通信せずに入力制限、版の更新、ポータル、公開の正常系と停止条件を検証します。GitHub Actions では PR で次版をリハーサルし、`main` 更新時に現行版を検証します。両方とも6本を独立した runner で実行します。
