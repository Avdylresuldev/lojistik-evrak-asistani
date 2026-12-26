"""python -m lojistik_evrak          kendi verinle kur ve çalıştır
python -m lojistik_evrak --demo   girişsiz, örnek belgelerle dene
"""

from lojistik_evrak.calistir import baslat
from lojistik_evrak.web import uygulama

if __name__ == "__main__":
    baslat("Evrak Asistanı", 5001, uygulama)
