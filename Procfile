web: gunicorn FishFactory.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 3 --timeout 60 --access-logfile - --error-logfile -
worker: python manage.py run_exchange_rate_scheduler
