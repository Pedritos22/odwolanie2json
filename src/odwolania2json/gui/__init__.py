"""GUI (WP9, opcjonalne): wgranie PDF-a albo folderu, typ pliku z pewnością i wynikowy JSON.

Lokalny serwer HTTP (FastAPI) i statyczny frontend bez kroku budowania (``gui/static/``).
Uruchomienie: ``python -m odwolania2json.gui`` albo ``gui.bat`` (README 13).
Przetwarzanie idzie tą samą ścieżką co CLI (``pipeline.process`` + ``writer.write``), więc
JSON w GUI jest identyczny z plikiem z ``output/``. CLI nie importuje tego pakietu.
"""
