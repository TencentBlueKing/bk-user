#!/usr/bin/env bash

python manage.py collectstatic
python manage.py compilemessages

# Keep deployment-provided arguments last so they can override the default.
export GUNICORN_CMD_ARGS="--keep-alive 80 ${GUNICORN_CMD_ARGS:-}"

command="gunicorn wsgi -w 16 --timeout 150 -b [::]:5000 -k gevent --max-requests 10240 --access-logfile '-' --access-logformat '%(h)s %(l)s %(u)s %(t)s \"%(r)s\" %(s)s %(b)s \"%(f)s\" \"%(a)s\" in %(L)s seconds' --log-level INFO --log-file=- --env prometheus_multiproc_dir=/tmp/"

## Run!
exec bash -c "$command"