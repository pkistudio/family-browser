"""All external repository names, paths and product order come from this allowlist."""
from dataclasses import dataclass
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
ORG = "pkistudio"
HUB = f"{ORG}/family-browser"
BUMP = ("patch", "minor", "major")
VERSION = r"(?:0|[1-9][0-9]{0,8})"
SHA = re.compile(r"[0-9a-f]{40}")


class FamilyError(Exception):
    """A failed precondition. The caller should stop, including pending writes."""


def require(value, message):
    if not value:
        raise FamilyError(message)


@dataclass(frozen=True)
class Product:
    id: str
    name: str
    repo: str
    site: str
    description: str
    kind: str

    @property
    def full(self):
        return f"{ORG}/{self.repo}"

    @property
    def package(self):
        return f"@{self.full}"

    @property
    def web(self):
        return f"https://github.com/{self.full}"

    @property
    def app(self):
        return f"https://{ORG}.github.io/{self.repo}/"

    @property
    def checks(self):
        paths = {".github/workflows/npm-publish.yml"}
        if self.kind != "radar":
            paths.add(".github/workflows/ci.yml")
        return paths


PRODUCTS = (
    Product("01", "DerEditor", "dereditor", "app/static",
            "DER・BER・PEM の構造をツリーで確認し、値を編集します。", "static"),
    Product("02", "X.509 Gadgets", "x509gadgets", "dist",
            "X.509 証明書や失効リスト（CRL）の内容を確認します。", "vite"),
    Product("03", "Key Gadgets", "keygadgets", "dist",
            "公開鍵や秘密鍵を確認し、鍵ペアや CSR を作成します。", "vite"),
    Product("04", "DER Builder", "derbuilder", "dist",
            "ASN.1 の要素を組み合わせて DER データを作成します。", "vite"),
    Product("05", "ASN.1 Resolver", "asn1resolver", "dist",
            "入力データに合う ASN.1 定義の候補と、その判定根拠を表示します。", "resolver"),
    Product("06", "ASN.1 Radar", "asn1radar", "site",
            "ファイル内の ASN.1 データを探します。PDF 署名や HEX・Base64 にも対応。", "radar"),
)


def select(raw):
    if raw == "all":
        return PRODUCTS
    parts = raw.split(",")
    result = tuple(p for p in PRODUCTS if p.id in parts)
    require(len(result) == len(parts), "Use all or unique IDs from 01 to 06, e.g. 01,06")
    return result


def version(raw):
    require(isinstance(raw, str) and re.fullmatch(r"\.".join([VERSION] * 3), raw),
            f"Expected a stable X.Y.Z version, got {raw!r}")
    return raw


def next_version(raw, bump):
    require(bump in BUMP, "Choose patch, minor or major")
    parts = list(map(int, version(raw).split(".")))
    index = 2 - BUMP.index(bump)
    parts[index] += 1
    return version(".".join(map(str, parts[:index+1] + [0] * (2-index))))
