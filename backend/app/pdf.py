"""Fixed-length A4 print-out: HTML/CSS template rendered to PDF by Playwright.

Layout is slot based so the PDF can never overflow its page limit:
  page 1  masthead + 1 hero + 4 cards
  page 2+ 6 cards (2 x 3, or 3 x 2 in landscape)
Posts fill the slots in score order. A post whose caption is too long for one card takes two cards, one
above the other (pack()), so its text is kept; that page then holds one post fewer.
Portrait and square pictures sit beside the text instead of above it, so they aren't cut down to a
thin strip; crops keep the upper part of a picture, where faces usually are. Captions are trimmed in the browser
(word by word, with an ellipsis) until they fit their box.
"""
import html
import logging
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote

from PIL import Image

from . import config, links
from .db import parse_dt

log = logging.getLogger("pdf")

FIRST_PAGE_SLOTS = 5
OTHER_PAGE_SLOTS = 6

FONTS = {
    "Garamond": "'EB Garamond', Garamond, 'Times New Roman', 'Liberation Serif', serif",
    "Times New Roman": "'Times New Roman', 'Liberation Serif', Times, serif",
    "Arial": "Arial, 'Liberation Sans', Helvetica, sans-serif",
    "Roboto": "Roboto, 'Inter', Arial, sans-serif",
    "Atkinson Hyperlegible": "'Atkinson Hyperlegible', Verdana, 'DejaVu Sans', sans-serif",
}

PAGE_PX = {"portrait": (794, 1123), "landscape": (1123, 794)}  # A4 at 96 dpi
TALL = 1.15  # width/height below this: picture beside the text
TALL_SHORT_CARD = 1.4  # the same in the shorter cards on page 1, where a 4:3 strip would lose its top
# characters of running text one card holds at 10 pt (measured in Chromium with Garamond): page 1 / later pages
CARD_CHARS = {"img": (210, 310), "noimg": (460, 660)}

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { background: #fff; color: #111; }
body { font-family: var(--font); font-size: var(--fs); line-height: 1.32; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
.page { width: 210mm; height: 297mm; padding: 10mm 11mm 12mm; position: relative; overflow: hidden; page-break-after: always; break-after: page; display: flex; flex-direction: column; gap: 4mm; }
.page:last-child { page-break-after: auto; break-after: auto; }
.mast { border-bottom: 2.2pt solid #111; padding-bottom: 2.5mm; text-align: center; flex: none; }
.mast .kicker { font-size: 0.78em; letter-spacing: .18em; text-transform: uppercase; display: flex; justify-content: space-between; border-bottom: .6pt solid #111; padding-bottom: 1.5mm; margin-bottom: 2mm; }
.mast h1 { font-size: 34pt; line-height: 1; font-weight: 700; letter-spacing: .01em; }
.mast .sub { font-style: italic; margin-top: 1.5mm; font-size: .95em; }
.runhead { flex: none; display: flex; justify-content: space-between; font-size: .78em; letter-spacing: .14em; text-transform: uppercase; border-bottom: 1pt solid #111; padding-bottom: 1.5mm; }
.foot { position: absolute; left: 11mm; right: 11mm; bottom: 5mm; display: flex; justify-content: space-between; font-size: 7.5pt; color: #555; border-top: .5pt solid #999; padding-top: 1mm; }
.hero { flex: none; height: 100mm; display: grid; grid-template-columns: 58% 1fr; grid-template-rows: minmax(0, 1fr); gap: 5mm; border-bottom: .8pt solid #111; padding-bottom: 4mm; }
.hero.noimg { grid-template-columns: 1fr; }
.hero img { width: 100%; height: 100%; min-height: 0; object-fit: cover; object-position: 50% 30%; display: block; }
.hero.tall { grid-template-columns: auto 1fr; }
.hero.tall img { width: auto; max-width: 100%; aspect-ratio: var(--ar); }
.hero .txt { display: flex; flex-direction: column; min-height: 0; }
.hero .label { font-size: .75em; text-transform: uppercase; letter-spacing: .15em; margin-bottom: 1.5mm; }
.hero h2 { font-size: 1.55em; line-height: 1.15; margin-bottom: 2mm; }
.hero .cap { font-size: 1.08em; }
.grid { flex: 1; min-height: 0; display: grid; grid-template-columns: 1fr 1fr; gap: 4mm 6mm; }
.grid.r2 { grid-template-rows: 1fr 1fr; }
.grid.r3 { grid-template-rows: 1fr 1fr 1fr; }
.card { min-height: 0; min-width: 0; display: flex; flex-direction: column; border-top: .8pt solid #111; padding-top: 2mm; }
.card .imgbox { flex: none; width: 100%; aspect-ratio: var(--ar, 1.9); max-height: 58%; margin-bottom: 2mm; }
.r2 .card .imgbox { max-height: 55%; }
.card img { width: 100%; height: 100%; object-fit: cover; object-position: 50% 30%; display: block; }
.card.tall { flex-direction: row; gap: 3mm; }
.card.tall .imgbox { width: auto; height: 100%; max-height: none; max-width: 55%; margin-bottom: 0; }
.body { flex: 1; min-height: 0; min-width: 0; display: flex; flex-direction: column; }
.who { font-weight: 700; font-size: .95em; }
.card img.ava, .hero img.ava { display: inline-block; width: 1.5em; height: 1.5em; border-radius: 50%; object-fit: cover; vertical-align: middle; margin-right: .4em; }
.meta { font-size: .78em; color: #444; margin-bottom: 1mm; }
.cap { flex: 1; min-height: 0; overflow: hidden; white-space: pre-line; overflow-wrap: anywhere; }
.card.noimg .cap { font-size: 1.12em; font-style: italic; }
.card.span .imgbox { max-height: 38%; }
.card.span.noimg .cap { font-size: 1.04em; }
.empty { border: .8pt dashed #999; display: flex; align-items: center; justify-content: center; color: #777; font-style: italic; text-align: center; padding: 6mm; }
/* landscape: hero on the left of page 1, three columns after */
.landscape .page { width: 297mm; height: 210mm; }
.landscape .mast h1 { font-size: 28pt; }
.spread { flex: 1; min-height: 0; display: grid; grid-template-columns: 44% 1fr; gap: 6mm; }
.landscape .hero { height: auto; min-height: 0; grid-template-columns: minmax(0, 1fr); grid-template-rows: 62% minmax(0, 1fr);
  gap: 3mm; border-bottom: 0; padding-bottom: 0; border-top: .8pt solid #111; padding-top: 2mm; }
.landscape .hero.noimg { grid-template-rows: minmax(0, 1fr); }
.landscape .hero.tall img { justify-self: start; }
.grid.c3 { grid-template-columns: 1fr 1fr 1fr; grid-template-rows: 1fr 1fr; }
.tag { display: inline-block; border: .6pt solid #111; border-radius: 1.5mm; padding: 0 1.4mm; font-size: .72em; margin-left: 1.5mm; vertical-align: 1pt; }
"""

FIT_JS = """
() => {
  for (const el of document.querySelectorAll('.cap')) {
    if (el.scrollHeight <= el.clientHeight + 1) continue;  // fits: printed exactly as posted
    if (el.dataset.short !== undefined) {   // too long: first the cleaned-up version (see clean_caption)
      el.textContent = el.dataset.short;
      delete el.dataset.short;
      if (el.scrollHeight <= el.clientHeight + 1) continue;
    }
    let words = el.textContent.split(/\\s+/);
    let lo = 0, hi = words.length;
    while (lo < hi) {                      // binary search the longest prefix that fits
      const mid = Math.ceil((lo + hi) / 2);
      el.textContent = words.slice(0, mid).join(' ') + ' …';
      if (el.scrollHeight <= el.clientHeight + 1) lo = mid; else hi = mid - 1;
    }
    el.textContent = lo > 0 ? words.slice(0, lo).join(' ') + ' …' : '';
  }
}
"""


# Tells the editor where each post sits on the page, in the order of the selected posts.
SPOTS_JS = """() => parent.postMessage({posts: [...document.querySelectorAll('.hero, .card')].map(e => {
  const r = e.getBoundingClientRect(); return {x: r.x + scrollX, y: r.y + scrollY, w: r.width, h: r.height} })}, '*')"""

# Fixed labels of the print-out; captions are printed as posted.
LABELS = {
    "en": {"issue": "Issue No.", "no": "No.", "for": "For", "sub": "your people, on paper", "top": "Top story",
           "life": "Life event", "holiday": "Holiday",
           "empty": "Nothing new from your creators in this period. Add more creators or widen the issue interval.",
           "months": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec"},
    "sv": {"issue": "Nummer", "no": "Nr", "for": "Till", "sub": "dina människor, på papper", "top": "Toppnyhet",
           "life": "Livshändelse", "holiday": "Semester",
           "empty": "Inget nytt från dina konton under perioden. Lägg till fler konton eller välj ett längre intervall.",
           "months": "jan feb mars apr maj juni juli aug sep okt nov dec"},
    "de": {"issue": "Ausgabe Nr.", "no": "Nr.", "for": "Für", "sub": "deine Menschen, auf Papier", "top": "Titelgeschichte",
           "life": "Lebensereignis", "holiday": "Urlaub",
           "empty": "Nichts Neues von deinen Konten in diesem Zeitraum. Füge mehr Konten hinzu oder wähle ein längeres Intervall.",
           "months": "Jan. Feb. März Apr. Mai Juni Juli Aug. Sep. Okt. Nov. Dez."},
}


def _date(s: str, lang: str) -> str:
    d = parse_dt(s)
    return f"{d.day}{'.' if lang == 'de' else ''} {LABELS[lang]['months'].split()[d.month - 1]} {d.year}"


@lru_cache(maxsize=4096)
def _ratio(path: str, mtime: float) -> float:
    try:
        with Image.open(path) as im:  # reads only the header
            w, h = im.size
        return w / h if h else 1.0
    except Exception:
        return 1.5


def _img(p: dict) -> tuple[str, float] | None:
    """The picture's URI and its width/height."""
    if not p.get("image_file"):
        return None
    f = config.MEDIA_DIR / p["image_file"]
    if not f.exists():
        return None
    return f.as_uri(), _ratio(str(f), f.stat().st_mtime)


def _tall(img: tuple[str, float] | None, below: float = TALL) -> str:
    """Closes the class attribute and gives the picture box the picture's shape: a portrait or square
    picture goes beside the text (box at most a bit taller than 3:4), a wide one above it."""
    if not img:
        return '"'
    if img[1] < below:
        return f' tall" style="--ar:{max(img[1], 0.7):.3f}"'
    return f'" style="--ar:{img[1]:.3f}"'


# ---- caption clean-up for print (the AI and the explanations still see the original) ----
_EMOJI = r"(?:[\U0001F000-\U0001FAFF☀-➿⬀-⯿][️\U0001F3FB-\U0001F3FF]*(?:‍[\U0001F000-\U0001FAFF☀-➿][️]*)*)"
_EMOJI_RUN = re.compile(rf"({_EMOJI}(?:\s*{_EMOJI}){{2}})(?:\s*{_EMOJI})+")  # 4 or more in a row
_TAG = r"#[^\s#]+"
_TAG_LINE = re.compile(rf"^[\s.·•|,-]*{_TAG}(?:[\s.·•|,-]*{_TAG})*[\s.·•|,-]*$")  # a line of only hashtags
_TRAILING_TAGS = re.compile(rf"(?:\s*{_TAG}[.,!]?)+\s*$")
_SPACER = re.compile(r"^\s*[.·•_—–-]{1,3}\s*$")  # the ". . ." lines people use to push hashtags down
_LINK_IN_BIO = re.compile(r"link (?:is )?(?:in|i) (?:my |the |der |min )?bio\b|länk i (?:min )?bio\b", re.I)


def clean_caption(text: str) -> str:
    """Shortens a caption for print without changing its words. Only used when the caption
    doesn't fit its box (FIT_JS); a caption that fits is printed as posted.
    Removes, in that case:
    hashtag-only lines and trailing hashtags, "link in bio" sentences, spacer lines and runs of
    empty lines are removed, and rows of more than 3 emoji are cut to 3. Mentions are kept."""
    lines = []
    for line in (text or "").replace("\r", "").split("\n"):
        if _TAG_LINE.match(line) or _SPACER.match(line):
            continue
        if _LINK_IN_BIO.search(line):  # drop the sentence that says it, keep the rest of the line
            line = " ".join(s for s in re.split(r"(?<=[.!?])\s+", line) if not _LINK_IN_BIO.search(s))
        lines.append(_EMOJI_RUN.sub(r"\1", line).rstrip())
    out = re.sub(r"\n{2,}", "\n", "\n".join(lines)).strip()  # no empty lines on paper
    return _TRAILING_TAGS.sub("", out).strip()


def _caption(p: dict) -> str:
    """The caption box: the text as posted, plus the cleaned-up version for when it doesn't fit."""
    original = (p.get("caption") or "").strip()
    if not original:
        return f'<div class="cap">{html.escape(p.get("description") or "")}</div>'
    short = clean_caption(original) or p.get("description") or ""
    extra = f' data-short="{html.escape(short)}"' if short != original else ""
    return f'<div class="cap"{extra}>{html.escape(original)}</div>'


def _tags(p: dict, lang: str) -> str:
    t = []
    if "life_events" in p["topics"]:
        t.append(LABELS[lang]["life"])
    elif "holiday_updates" in p["topics"]:
        t.append(LABELS[lang]["holiday"])
    return "".join(f'<span class="tag">{x}</span>' for x in t)


def _ava(p: dict) -> str:
    f = config.MEDIA_DIR / p["username"] / "_avatar.jpg"
    return f'<img class="ava" src="{f.as_uri()}">' if f.exists() else ""


def _text_len(p: dict) -> int:
    """Roughly how much room a caption takes when printed (its cleaned-up version, see FIT_JS)."""
    original = (p.get("caption") or "").strip()
    text = (clean_caption(original) or p.get("description") or "") if original else (p.get("description") or "")
    return len(text) + 40 * text.count("\n")


def _too_long(p: dict, first_page: bool, fs: float) -> bool:
    chars = CARD_CHARS["img" if _img(p) else "noimg"][0 if first_page else 1] * (10.0 / fs) ** 2
    return _text_len(p) > chars


def _grid(landscape: bool, first_page: bool) -> tuple[int, int]:
    """Columns and rows of a page's card grid."""
    return (2, 2) if first_page else ((3, 2) if landscape else (2, 3))


def pack(posts: list[dict], page_limit: int, landscape: bool, fs: float) -> list[list[tuple[dict, int, int, int]]]:
    """Places the posts after the hero on the pages: per page a list of (post, column, row, rows taken).
    In score order; a long post takes two cards in one column; a post that doesn't fit where the page has
    room waits for the next page, and later, shorter posts fill the gap. What doesn't fit is left out."""
    queue, pages = list(posts), []
    for i in range(max(1, int(page_limit))):
        cols, rows = _grid(landscape, i == 0)
        free = [[True] * cols for _ in range(rows)]
        placed, waiting = [], []
        for p in queue:
            span = 2 if _too_long(p, i == 0, fs) else 1
            spot = next(((c, r) for r in range(rows - span + 1) for c in range(cols)
                         if all(free[r + k][c] for k in range(span))), None)
            if spot is None:
                waiting.append(p)
                continue
            c, r = spot
            for k in range(span):
                free[r + k][c] = False
            placed.append((p, c, r, span))
        pages.append(placed)
        queue = waiting
    return pages


def fit(posts: list[dict], mag: dict, user: dict) -> list[dict]:
    """The posts that are printed (the hero and every packed post), in their order."""
    if not posts:
        return []
    fs = _fs(user)
    placed = {id(p) for page in pack(posts[1:], mag["page_limit"], mag.get("orientation") == "landscape", fs) for p, *_ in page}
    return [posts[0]] + [p for p in posts[1:] if id(p) in placed]


def _pos(c: int, r: int, span: int) -> str:
    return f' style="grid-column:{c + 1};grid-row:{r + 1} / span {span}"'


def _fs(user: dict) -> float:
    return 10.0 * max(70, min(int(user.get("text_size") or 100), 180)) / 100


def _card(p: dict | None, lang: str, tall_below: float = TALL, pos: str = "", span: int = 1) -> str:
    if p is None:
        return f'<div class="card"{pos}></div>'
    img = _img(p)
    imgtag = f'<div class="imgbox"><img src="{img[0]}"></div>' if img else ""
    tall = _tall(img, 0 if span > 1 else tall_below)  # a double card puts its picture on top
    if pos:  # one style attribute: the picture's shape and the grid position
        g = pos[len(' style="'):-1]
        tall = tall[:-1] + ";" + g + '"' if 'style="' in tall else tall[:-1] + '" style="' + g + '"'
    return (f'<div class="card{"" if img else " noimg"}{" span" if span > 1 else ""}{tall}>{imgtag}<div class="body">'
            f'<div class="who">{_ava(p)}{html.escape(p["full_name"])}{_tags(p, lang)}</div>'
            f'<div class="meta">@{html.escape(p["username"])} · {_date(p["taken_at"], lang)}</div>'
            f'{_caption(p)}</div></div>')


def build_html(mag: dict, user: dict, issue_no: int, posts: list[dict], window_start: str, window_end: str) -> str:
    font = FONTS.get(user.get("font") or "Garamond", FONTS["Garamond"])
    fs = _fs(user)
    title = html.escape(mag["title"])
    who = html.escape(user.get("name") or user["code"])
    lang = user.get("lang") if user.get("lang") in LABELS else "en"
    L = LABELS[lang]
    ws, we = _date(window_start, lang), _date(window_end, lang)
    n_pages = max(1, int(mag["page_limit"]))
    landscape = mag.get("orientation") == "landscape"
    pages = []

    hero = posts[0] if posts else None
    rest = posts[1:]
    if hero:
        img = _img(hero)
        hero_html = (f'<div class="hero{"" if img else " noimg"}{_tall(img)}>'
                     + (f'<img src="{img[0]}">' if img else "")
                     + f'<div class="txt"><div class="label">{L["top"]}{_tags(hero, lang)}</div>'
                       f'<h2>{_ava(hero)}{html.escape(hero["full_name"])}</h2>'
                       f'<div class="meta">@{html.escape(hero["username"])} · {_date(hero["taken_at"], lang)}</div>'
                       f'{_caption(hero)}</div></div>')
    else:
        hero_html = f'<div class="hero noimg"><div class="empty">{L["empty"]}</div></div>'
    layout = pack(rest, n_pages, landscape, fs)

    def cards_html(i: int) -> str:
        cols, rows = _grid(landscape, i == 0)
        used = {(c, r + k) for _, c, r, s in layout[i] for k in range(s)}
        out = [_card(p, lang, TALL_SHORT_CARD if i == 0 else TALL, _pos(c, r, s), s) for p, c, r, s in layout[i]]
        out += [_card(None, lang, pos=_pos(c, r, 1)) for r in range(rows) for c in range(cols) if (c, r) not in used]
        return "".join(out)

    cards = f'<div class="grid r2">{cards_html(0)}</div>'
    pages.append(
        f'<section class="page"><header class="mast"><div class="kicker"><span>{L["issue"]} {issue_no}</span>'
        f'<span>{ws} – {we}</span><span>{L["for"]} {who}</span></div><h1>{title}</h1>'
        f'<div class="sub">The Social Times · {L["sub"]}</div></header>'
        + (f'<div class="spread">{hero_html}{cards}</div>' if landscape else hero_html + cards)
        + f'<div class="foot"><span>{title} · {L["no"]} {issue_no}</span><span>1 / {n_pages}</span></div></section>')
    for i in range(1, n_pages):
        pages.append(
            f'<section class="page"><div class="runhead"><span>{title}</span><span>{ws} – {we}</span></div>'
            f'<div class="grid {"c3" if landscape else "r3"}">{cards_html(i)}</div>'
            f'<div class="foot"><span>{title} · {L["no"]} {issue_no}</span><span>{i + 1} / {n_pages}</span></div></section>')
    return (f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{title}</title>'
            f'<style>@page {{ size: A4 {"landscape" if landscape else "portrait"}; margin: 0; }}'
            f':root{{--font:{font};--fs:{fs:.2f}pt}}{CSS}</style></head>'
            f'<body class="{"landscape" if landscape else "portrait"}">{"".join(pages)}</body></html>')


def preview_html(*args) -> str:
    """Same page for the browser: images over HTTP, captions fitted on load."""
    return for_browser(build_html(*args))


def for_browser(text: str) -> str:
    # local image files become signed /media links (pictures are only shown to logged-in participants)
    h = re.sub(re.escape(config.MEDIA_DIR.as_uri()) + r"/([^\"'<>\s]+)", lambda m: links.media_url(unquote(m.group(1))), text)
    return h.replace("</body>", f"<script>addEventListener('load', {FIT_JS.strip()}); addEventListener('load', {SPOTS_JS})</script></body>")


def render(html_text: str, out_dir: Path, stem: str) -> tuple[Path, Path]:
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{stem}.html"
    pdf_path = out_dir / f"{stem}.pdf"
    thumb_path = out_dir / f"{stem}.png"
    html_path.write_text(html_text, encoding="utf-8")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=config.CHROMIUM_EXECUTABLE, args=["--no-sandbox"])
        try:
            w, h = PAGE_PX["landscape" if '<body class="landscape">' in html_text else "portrait"]
            page = browser.new_page(viewport={"width": w, "height": h})
            page.emulate_media(media="print")
            page.goto(html_path.as_uri(), wait_until="load", timeout=60000)
            page.evaluate(FIT_JS)
            page.pdf(path=str(pdf_path), format="A4", print_background=True, prefer_css_page_size=True)
            page.locator(".page").first.screenshot(path=str(thumb_path), scale="css")
        finally:
            browser.close()
    return pdf_path, thumb_path
