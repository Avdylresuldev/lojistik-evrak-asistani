FROM python:3.13-slim
WORKDIR /uygulama
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY lojistik_evrak lojistik_evrak
COPY ornekler ornekler
RUN useradd --system evrak && mkdir /kayitlar && chown evrak /kayitlar
USER evrak
ENV VERI_KLASORU=/kayitlar TZ=Europe/Istanbul PYTHONUNBUFFERED=1
VOLUME /kayitlar
EXPOSE 5001
HEALTHCHECK CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:5001/saglik', timeout=3)"
CMD ["python", "-m", "lojistik_evrak", "--acik"]
