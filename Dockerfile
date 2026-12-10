FROM python:3.13-slim AS build
WORKDIR /app
COPY pyproject.toml README.md ./
COPY analyst ./analyst
COPY evals ./evals
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/mpl ADA_DATA_DIR=/data \
    ADA_DOCS_DIR=/app/docs/datos ADA_MODELS_FILE=/app/config/models.yaml
# parches de seguridad del sistema y de setuptools que la imagen base aún no trae
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 analyst && mkdir /data && chown analyst /data
COPY --from=build /install /usr/local
# después de copiar las dependencias: alguna arrastra un setuptools antiguo (CVE-2025-47273)
RUN pip install --no-cache-dir --upgrade pip "setuptools>=78.1.1" \
    && for f in $(grep -rIls "70\.3\.0" / --exclude-dir=proc --exclude-dir=sys --exclude-dir=dev 2>/dev/null | grep -iE "METADATA|PKG-INFO|setuptools"); do \
         echo "setuptools antiguo en: $f"; \
         case "$f" in */METADATA|*/PKG-INFO) rm -rf "$(dirname "$f")";; esac; done
WORKDIR /app
COPY config ./config
COPY docs/datos ./docs/datos
USER analyst
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')"
# Genera el warehouse de ejemplo si el volumen está vacío y levanta la API.
CMD ["sh", "-c", "[ -f /data/warehouse.duckdb ] || analyst seed; exec analyst serve --host 0.0.0.0"]
