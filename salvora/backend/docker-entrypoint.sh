#!/bin/sh
set -eu

mkdir -p "$DJANGO_MEDIA_ROOT"
chown app:app "$DJANGO_MEDIA_ROOT"

if [ "$#" -gt 0 ]; then
    exec runuser -u app -- "$@"
fi

exec runuser -u app -- sh -c \
    'python manage.py migrate --noinput && exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers ${WEB_CONCURRENCY:-3} --access-logfile -'
