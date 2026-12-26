"""python -m lojistik_evrak --demo   örnek belgelerle arayüzü açar: http://127.0.0.1:5001"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from .cikarim import varsayilan_cikarici
from .depo import Depo
from .web import uygulama


def main() -> None:
    p = argparse.ArgumentParser(description="Lojistik evrak asistanı")
    p.add_argument("--demo", action="store_true", help="ornekler/ klasörünü yükle, kayıt tutma")
    p.add_argument("--port", type=int, default=5001)
    a = p.parse_args()
    depo = Depo(":memory:" if a.demo else os.environ.get("EVRAK_DB", "evrak.db"))
    if a.demo:
        cikarici, _ = varsayilan_cikarici()
        for yol in sorted(Path("ornekler").glob("*.pdf")):
            depo.isle(yol.name, yol.read_bytes(), cikarici)
    uygulama(depo).run(port=a.port)


if __name__ == "__main__":
    main()
