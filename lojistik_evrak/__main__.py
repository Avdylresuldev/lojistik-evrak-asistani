"""python -m lojistik_evrak --demo   örnek belgelerle arayüzü açar: http://127.0.0.1:5001"""

from __future__ import annotations

import argparse
import os
from datetime import date
from pathlib import Path

from .cikarim import varsayilan_cikarici
from .depo import Depo
from .muhasebe import Muhasebe, ornek_yukle
from .web import uygulama


def main() -> None:
    p = argparse.ArgumentParser(description="Lojistik evrak asistanı")
    p.add_argument("--demo", action="store_true", help="ornekler/ klasörünü yükle, kayıt tutma")
    p.add_argument("--port", type=int, default=5001)
    a = p.parse_args()
    depo = Depo(":memory:" if a.demo else os.environ.get("EVRAK_DB", "evrak.db"))
    defter = Muhasebe(depo.db)
    if a.demo:
        cikarici, _ = varsayilan_cikarici()
        for yol in sorted(Path("ornekler").glob("*.pdf")):
            depo.isle(yol.name, yol.read_bytes(), cikarici)
        ornek_yukle(defter, cikarici)
    # Örnek faturalar Aralık 2026 tarihli; demo o güne göre çalışır.
    uygulama(depo, muhasebe_defteri=defter, bugun=date(2026, 12, 28) if a.demo else None).run(port=a.port)


if __name__ == "__main__":
    main()
