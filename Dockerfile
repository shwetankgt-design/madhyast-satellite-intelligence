# One image, three roles: API (Cloud Run service), worker and scheduler-tick (Cloud Run jobs).
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

# rasterio / pyproj / shapely wheels bundle GDAL, PROJ and GEOS; the GDAL wheel still needs libexpat from the OS
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY src ./src
RUN pip install --upgrade pip && pip install .

COPY alembic.ini ./
COPY migrations ./migrations
# source files keep the build host's modes; make them readable for the non-root user (alembic imports src/)
RUN chmod -R a+rX /app

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8080
ENTRYPOINT ["madhyast-sat"]
CMD ["api", "--port", "8080"]
