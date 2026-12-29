# The only environment experiments run in. Packages are fixed because runs have no network.
FROM python:3.11-slim@sha256:460ebf263e489b10d56154d7e3f4380623a3dbbb28c1c71d49a0a9766864801d

COPY requirements.txt /opt/requirements.txt
RUN pip install --no-cache-dir --require-hashes --only-binary :all: -r /opt/requirements.txt \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin sandbox
COPY runner.py /opt/runner.py

# A fixed hash seed, because code that uses hash() would otherwise give other results every time.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONHASHSEED=0 HOME=/tmp
USER 10001:10001
WORKDIR /workspace
ENTRYPOINT ["python", "-I", "/opt/runner.py"]
