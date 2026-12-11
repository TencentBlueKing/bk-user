#!/bin/bash

python manage.py compilemessages

python manage.py collectstatic --noinput || echo "collectstatic failed, skipping..."

# API 网关到后端使用 HTTP/1.1 长连接（keepalive_timeout 60s），gevent worker 下必须关闭 keep-alive，否则会偶发 502
# 注意：请勿开启 --preload，OTel 在 wsgi.py 中按 Worker 进程独立初始化，开启 --preload 会导致导出线程跨 fork 失效
command="gunicorn bkuser.wsgi -k gevent -w 8 --threads 2 --max-requests 10240 --max-requests-jitter 50 --timeout 60 --keep-alive 0 -b [::]:${PORT:-8000} --access-logfile - --error-logfile - --access-logformat '[%(h)s] %({x-request-id}i)s %(u)s %(t)s \"%(r)s\" %(s)s %(D)s %(b)s \"%(f)s\" \"%(a)s\"'"
exec bash -c "$command"
