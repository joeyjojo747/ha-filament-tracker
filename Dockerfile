# Base image tag from the Home Assistant app docs (Oct 2026). BUILD_FROM is no longer
# passed by the Supervisor, so the base is fixed here.
FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY run.sh /run.sh
RUN chmod a+x /run.sh

CMD ["/run.sh"]
