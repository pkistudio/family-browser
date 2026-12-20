"""Render a static portal with no JavaScript, browser credentials or API calls."""
from datetime import datetime, timezone, timedelta
from html import escape
from shutil import copyfile
from string import Template

from .catalog import PRODUCTS, HUB, OUT, ROOT, require
from .versions import encode


def icon(name):
    return f'<svg class="icon" aria-hidden="true"><use href="#{name}"/></svg>'


def badge(ok):
    label = "main と一致" if ok else "要確認"
    kind = "good" if ok else "alert"
    return f'<span class="{kind}" title="{label}">{icon("check" if ok else "warn")}<span class="sr">{label}</span></span>'


def card(p, data):
    tag = escape(data["release"]["tag"])
    latest = escape(data["npm"]["latest"])
    current = escape(data["version"])
    checks = data["checks"]
    return f"""
      <article class="tool-{p.id}">
        <div class="head"><span class="symbol">{icon(p.id)}</span><span class="number">{p.id}</span></div>
        <h2><a href="{p.app}">{escape(p.name)} {icon('arrow')}</a></h2>
        <p>{escape(p.description)}</p>
        <div class="channels">
          <a href="{p.app}">{badge(checks['pages'])}Pages<span class="sr"> で {escape(p.name)} を開く</span></a>
          <a href="{p.web}/releases/tag/{tag}">{badge(checks['release'])}Release <code>{tag}</code><span class="sr"> {escape(p.name)}</span></a>
          <a href="https://www.npmjs.com/package/{p.package}/v/{latest}">{badge(checks['npm'])}npm <code>{latest}</code><span class="sr"> {escape(p.name)}</span></a>
        </div>
        <div class="version"><a href="{p.web}">{p.repo}</a><span>main <code>v{current}</code></span></div>
      </article>"""


def render(data, dest=OUT / "portal"):
    entries = data["products"]
    require([r["id"] for r in entries] == [p.id for p in PRODUCTS], "Expected all six products")
    rows = []
    by_id = {p.id: (p, r) for p, r in zip(PRODUCTS, entries)}
    for p, entry in by_id.values():
        for dep in entry["dependencies"]:
            other, published = by_id[dep["id"]]
            pin = escape(dep["spec"])
            latest = escape(published["npm"]["latest"])
            rows.append(f'<tr><th scope="row">{p.name}</th><td>{other.name}</td>'
                        f'<td>{escape(dep["kind"])}</td><td><code>{pin}</code></td>'
                        f'<td><code>{latest}</code></td></tr>')
    matched = sum(r["verified"] for r in entries)
    ok = matched == len(PRODUCTS)
    when = datetime.fromisoformat(data["checked"]).astimezone(timezone(timedelta(hours=9)))
    src = ROOT / "portal"
    page = Template((src / "index.html").read_text()).substitute(
        github=f"https://github.com/{HUB}", arrow=icon("arrow"), branch=icon("branch"),
        health="good" if ok else "alert", icon=icon("check" if ok else "warn"), matched=matched,
        iso=when.isoformat(), checked=when.strftime("%Y.%m.%d %H:%M"),
        cards="".join(card(p, r) for p, r in by_id.values()), rows="".join(rows))
    dest.mkdir(exist_ok=True, parents=True)
    for asset in ("family.css", "mark.svg"):
        copyfile(src / asset, dest / asset)
    (dest / "index.html").write_text(page)
    (dest / "status.json").write_text(encode(data))
    print(f"Portal: {dest}")
