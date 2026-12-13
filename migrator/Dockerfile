FROM python:3.12-slim
WORKDIR /src
COPY migrator/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY migrator ./migrator
WORKDIR /src/migrator
CMD ["alembic", "upgrade", "head"]
