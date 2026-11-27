ARG BUILD_FROM=python:3.13-alpine
FROM ${BUILD_FROM}

RUN pip install --no-cache-dir aiohttp pyyaml packaging python-dateutil requests pydantic

WORKDIR /app
COPY app /app

EXPOSE 8099
CMD ["python", "-u", "/app/server.py"]
