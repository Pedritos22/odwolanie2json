"""Zbiór `scan-sim` (README 8.1, WP10): PDF-y z tekstem zamienione na skany bez warstwy tekstowej.

    python -m eval.simulate_scans --src data/hacknation-2026/dane --out data/scan-sim/holdout --cases holdout

Każda strona jest renderowana i psuta jak przy skanowaniu: skala szarości, lekki obrót,
czasem 180°, spadek kontrastu, rozmycie, szum i kompresja JPEG. Parametry zależą tylko od
ziarna i ścieżki pliku, więc zbiór jest powtarzalny. Pliki JSON (referencje) są kopiowane
bez zmian, żeby ewaluacja F1 działała na tym samym drzewie. Parametry stron trafiają do
``manifest.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import re
import shutil
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageChops, ImageEnhance, ImageFilter

CASE_RE = re.compile(r"przyklad_(\d+)")


def in_split(case_dir: str, split: str) -> bool:
    """`holdout` to sprawy o numerze podzielnym przez 3, `dev` to reszta (README 8.1)."""
    m = CASE_RE.fullmatch(case_dir)
    if m is None:
        return False
    holdout = int(m.group(1)) % 3 == 0
    return split == "all" or (split == "holdout") == holdout


def _noise(size: tuple[int, int], sigma: float, rng: random.Random) -> Image.Image:
    """Szum wokół 128 o odchyleniu ``sigma`` z zasianego generatora (``effect_noise`` nie jest powtarzalny)."""
    uniform = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    scale = sigma / 73.6  # odchylenie rozkładu jednostajnego na 0-255
    return uniform.point(lambda v: round(128 + (v - 128) * scale))


def degrade(page: Image.Image, rng: random.Random) -> tuple[Image.Image, dict]:
    params = {
        "gray": rng.random() < 0.7,
        "angle": round(rng.uniform(-1.5, 1.5), 2),
        "upside_down": rng.random() < 0.05,
        "contrast": round(rng.uniform(0.7, 1.0), 2),
        "brightness": round(rng.uniform(0.95, 1.1), 2),
        "blur": round(rng.uniform(0.0, 0.8), 2),
        "noise_sigma": round(rng.uniform(4, 18), 1),
        "jpeg_quality": rng.randint(40, 75),
    }
    img = page.convert("L") if params["gray"] else page.convert("RGB")
    fill = 255 if img.mode == "L" else (255, 255, 255)
    img = img.rotate(params["angle"], Image.Resampling.BICUBIC, expand=True, fillcolor=fill)
    if params["upside_down"]:
        img = img.rotate(180)
    img = ImageEnhance.Contrast(img).enhance(params["contrast"])
    img = ImageEnhance.Brightness(img).enhance(params["brightness"])
    if params["blur"] > 0.05:
        img = img.filter(ImageFilter.GaussianBlur(params["blur"]))
    img = ImageChops.add(
        img, _noise(img.size, params["noise_sigma"], rng).convert(img.mode), offset=-128
    )
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=params["jpeg_quality"])
    return Image.open(io.BytesIO(buf.getvalue())).convert(img.mode), params


def simulate_pdf(src: Path, dst: Path, seed: int, dpi: int, key: str) -> list[dict]:
    rng = random.Random(int(hashlib.sha256(f"{seed}:{key}".encode()).hexdigest()[:16], 16))
    doc = pdfium.PdfDocument(src)
    pages, manifest = [], []
    try:
        for i in range(len(doc)):
            page_dpi = rng.choice([dpi, dpi, 150, 300])
            rendered = doc[i].render(scale=page_dpi / 72).to_pil()
            img, params = degrade(rendered, rng)
            pages.append(img)
            manifest.append({"page": i, "dpi": page_dpi, **params})
    finally:
        doc.close()
    dst.parent.mkdir(parents=True, exist_ok=True)
    pages[0].save(dst, format="PDF", save_all=True, append_images=pages[1:], resolution=dpi)
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--src", type=Path, required=True, help="np. data/hacknation-2026/dane")
    ap.add_argument("--out", type=Path, required=True, help="np. data/scan-sim/holdout")
    ap.add_argument("--cases", choices=["dev", "holdout", "all"], default="holdout")
    ap.add_argument("--with-negatives", action="store_true", help="także dane/negatywne/")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--dpi", type=int, default=200)
    ap.add_argument("--limit", type=int, help="tylko pierwsze N spraw (szybki test)")
    args = ap.parse_args(argv)

    dirs = sorted(d for d in args.src.iterdir() if d.is_dir() and in_split(d.name, args.cases))
    if args.limit:
        dirs = dirs[: args.limit]
    if args.with_negatives and (args.src / "negatywne").is_dir():
        dirs.append(args.src / "negatywne")
    manifest: dict[str, list[dict]] = {}
    for d in dirs:
        for f in sorted(d.rglob("*")):
            rel = f.relative_to(args.src)
            if f.suffix.lower() == ".pdf":
                manifest[rel.as_posix()] = simulate_pdf(
                    f, args.out / rel, args.seed, args.dpi, rel.as_posix()
                )
            elif f.suffix.lower() == ".json":
                (args.out / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, args.out / rel)
        print(f"{d.name}: gotowe", file=sys.stderr)
    args.out.mkdir(parents=True, exist_ok=True)
    meta = {"src": str(args.src), "cases": args.cases, "seed": args.seed, "dpi": args.dpi}
    (args.out / "manifest.json").write_text(
        json.dumps({**meta, "files": manifest}, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )
    print(f"{len(manifest)} PDF-ów → {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
