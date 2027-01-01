# Two environments: the tests run without the plugin; the `pytest` they start has it installed.
FROM python:3.12-slim
RUN pip install --no-cache-dir "pytest>=8.1"
RUN python -m venv /client
COPY pyproject.toml README.md /src/
COPY testtorrent /src/testtorrent
RUN /client/bin/pip install --no-cache-dir --editable /src
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /src
ENTRYPOINT ["pytest", "-p", "no:cacheprovider"]
