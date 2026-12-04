FROM ghcr.io/harry0703/moneyprinterturbo:v1.3.7@sha256:999fbf91934e763a6405b4aecce9a2acaa84c76d0dcae39cf2cf170e9d530889

# The base image's edge-tts==7.2.7 uses a trusted-client token Microsoft now
# rejects with a 403 on every request (reproduced 2026-12-04), failing every
# video's audio stage. 7.3.1 carries a current token and keeps srt_composer.Subtitle,
# which app/services/voice.py imports and 7.4+ removed - bump past it only once
# that import is updated too.
RUN pip install --no-cache-dir --upgrade "edge-tts==7.3.1"

# This isolated build context deliberately contains no runtime configuration or
# provider credentials.  The existing read-only config mount remains the only
# place where those values are available.
COPY sitecustomize.py /opt/moneyprinter-accelerator/sitecustomize.py
COPY moneyprinter_accelerator.py /opt/moneyprinter-accelerator/moneyprinter_accelerator.py
ENV PYTHONPATH=/opt/moneyprinter-accelerator
