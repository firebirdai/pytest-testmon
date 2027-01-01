ARG PYTHON=3.12
FROM python:${PYTHON}-slim
RUN apt-get update && apt-get install -y --no-install-recommends strace && pip install "pytest>=8" "pytest-testmon==2.4.2" "coverage==7.18.1"
