"""Per-town share cards: seven numbers a resident would actually forward.

One PNG per town, 1200x630, drawn from data/towns.json via towns.briefs()
plus the local mill-rate and home-sale cards via towns._local_town_extras() —
the same numbers, ranks, denominators and vintage the town file shows, so a
shared card can never disagree with the page it came from.
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from PIL import Image, ImageDraw  # noqa: E402
from _brand import BG2, PANEL, LINE, INK, DIM, ACC, SITE, font, wrap  # noqa: E402
from ctsignal import towns  # noqa: E402

W, H = 1200, 630
SERIF_T = font(__import__("_brand").SERIF, 64)
BOLD = font(__import__("_brand").SANS, 30, 1)
VAL = font(__import__("_brand").SANS, 38, 1)
BIG = font(__import__("_brand").SANS, 44, 1)
CAP = font(__import__("_brand").SANS, 20)
RANK = font(__import__("_brand").SANS, 19, 1)
SMALL = font(__import__("_brand").SANS, 22)
FIVE = [("income", "Median household income"), ("poverty", "Below poverty line"),
        ("rent", "Median gross rent"), ("value", "Median home value"),
        ("age", "Median age")]
IDX = {"income": 2, "poverty": 3, "rent": 4, "value": 5, "age": 1}


def fmt(key: str, v) -> str:
    if v is None:
        return "\u2014"
    if key == "poverty":
        return f"{v:.1f}%"
    if key == "age":
        return str(round(v))
    if key == "pop":
        return f"{v:,.0f}"
    if key == "mill":
        return f"{v:,.2f}"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    return f"${v:,.0f}"


def _ord(n: int) -> str:
    suf = ("th" if 11 <= n % 100 <= 13
           else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))
    return f"{n}{suf}"


def cover(slug: str, t: dict, n: dict, vintage: str,
          extra: dict | None = None, meta: dict | None = None) -> Image.Image:
    extra = extra or {}
    meta = meta or {}
    img = Image.new("RGB", (W, H), BG2)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 76], fill=PANEL)
    d.text((48, 24), "CT", font=BOLD, fill=INK)
    d.text((48 + d.textlength("CT", font=BOLD) + 12, 24), "Signal",
           font=BOLD, fill=ACC)
    d.text((W - 48 - d.textlength(SITE.replace("https://", ""), font=SMALL),
            28), SITE.replace("https://", ""), font=SMALL, fill=DIM)
    d.text((48, 104), t["n"], font=SERIF_T, fill=INK)
    v = t["v"]
    pop = fmt("pop", v[0][0])
    sub = f"Connecticut \u00b7 {vintage} \u00b7 population {pop}"
    d.text((48, 186), sub, font=CAP, fill=DIM)
    bw, gap, x0, y0 = 212, 12, 48, 228
    for i, (key, label) in enumerate(FIVE):
        x = x0 + i * (bw + gap)
        d.rectangle([x, y0, x + bw, y0 + 176], fill=PANEL, outline=LINE)
        val, rank = v[IDX[key]]
        lines = wrap(d, fmt(key, val), VAL, bw - 28)
        for j, line in enumerate(lines[:2]):
            d.text((x + 14, y0 + 16 + j * 44), line, font=VAL, fill=INK)
        rk = ("\u2014" if rank is None
              else f"{_ord(rank)}-highest of {n.get(key, '?')}")
        d.text((x + 14, y0 + 92), rk, font=RANK, fill=ACC)
        for j, line in enumerate(wrap(d, label, CAP, bw - 28)[:2]):
            d.text((x + 14, y0 + 122 + j * 23), line, font=CAP, fill=DIM)
    # A second, wider strip for the two local numbers residents share most:
    # the tax rate behind their bill and what homes actually sold for.
    mill_fy = str(meta.get("mill_fy") or "FY2027")
    sale_yr = str(meta.get("sale_yr") or "2024")
    bottom = [
        (fmt("mill", extra.get("mill")), f"{mill_fy} mill rate",
         (f"{_ord(extra['mill_r'])}-highest of {meta.get('mill_n', 169)}"
          if isinstance(extra.get("mill_r"), int) else "\u2014")),
        (fmt("sale", extra.get("sale")), f"{sale_yr} median home sale",
         (f"{_ord(extra['sale_r'])}-highest of {meta.get('sale_n', 150)}"
          if isinstance(extra.get("sale_r"), int) else "\u2014")),
    ]
    bw2, y1 = (W - 2 * 48 - gap) // 2, 420
    for i, (value, label, rk) in enumerate(bottom):
        x = 48 + i * (bw2 + gap)
        d.rectangle([x, y1, x + bw2, y1 + 138], fill=PANEL, outline=LINE)
        d.text((x + 18, y1 + 12), label, font=CAP, fill=DIM)
        d.text((x + 18, y1 + 42), value, font=BIG, fill=INK)
        d.text((x + 18, y1 + 102), rk, font=RANK, fill=ACC)
    d.text((48, H - 52), "Know where you live \u00b7 ctsignal.org/town/" + slug,
           font=CAP, fill=DIM)
    return img


def main() -> int:
    b = towns.briefs()
    if not b:
        print("no towns data"); return 1
    extras, meta = towns._local_town_extras()
    out = 0
    for slug, t in b["towns"].items():
        img = cover(slug, t, b["n"], b["vintage"],
                    extras.get(slug), meta)
        dst = Path(__file__).resolve().parent.parent / "assets" / f"town-{slug}.png"
        img.save(dst, optimize=True)
        out += 1
    print(f"drew {out} town share cards")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
