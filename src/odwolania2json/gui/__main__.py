"""``python -m odwolania2json.gui``: lokalny serwer GUI (README 13). Własność: WP9."""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import webbrowser
from pathlib import Path

from ..__main__ import _uncertainty_overrides, load_dotenv
from ..llm.decision import make_clients
from ..llm.ocr_client import make_ocr_client
from ..models import Clients
from ..registry import DEFAULT_CONFIG_DIR, ConfigError, load


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m odwolania2json.gui",
        description="GUI: wgraj plik, zobacz typ, JSON i źródło każdej wartości obok dokumentu.",
    )
    ap.add_argument("--host", default="127.0.0.1", help="adres (domyślnie tylko ten komputer)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_DIR)
    ap.add_argument(
        "--workdir", type=Path, default=Path(".cache/gui"), help="pliki wgrane i ich wyniki"
    )
    ap.add_argument("--no-api", action="store_true", help="bez modeli przez API (README 5)")
    ap.add_argument(
        "--no-llm",
        action="store_true",
        help="typ pliku z modelu decyzyjnego (Basal), ekstrakcja bez generatywnego LLM",
    )
    ap.add_argument("--no-uncertainty", action="store_true", help="bez oznaczania niepewności")
    ap.add_argument("--uncertain-output", choices=["best_guess", "empty_object"])
    ap.add_argument("--no-browser", action="store_true", help="nie otwieraj przeglądarki")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    try:  # GUI jest opcjonalne: brak zależności nie może psuć CLI
        import uvicorn

        from .app import create_app, run_info
        from .store import FileStore
    except ImportError as exc:
        print(f"Brak zależności GUI ({exc.name}): pip install -r requirements.txt", file=sys.stderr)
        return 2

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    load_dotenv(Path(".env"))
    try:
        cfg, registry = load(args.config)
    except ConfigError as exc:
        print("Błędy konfiguracji:\n  " + "\n  ".join(exc.errors), file=sys.stderr)
        return 2
    cfg = _uncertainty_overrides(cfg, args.uncertain_output, args.no_uncertainty)
    clients = make_clients(cfg, use_api=not args.no_api)
    if args.no_llm:  # lekki tryb: Basal decyduje o typie, pola tylko z regex/choice/derived
        clients = Clients(decision=clients.decision, llm=None)
    store = FileStore(args.workdir, cfg, registry, clients, make_ocr_client(cfg))
    store.start()
    app = create_app(store, info=run_info(store, use_api=not args.no_api))

    url = (
        f"http://{'localhost' if args.host in {'127.0.0.1', '0.0.0.0'} else args.host}:{args.port}/"
    )
    print(f"GUI: {url}  (zatrzymanie: Ctrl+C)", flush=True)
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, (url,)).start()
    uvicorn.run(
        app, host=args.host, port=args.port, log_level="info" if args.verbose else "warning"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
