# دليل نشر نظام ربوع الوطن — FishFactory ERP

## 1. المتطلبات
- Python 3.10+
- حزم الإنتاج في `requirements.txt` (تتضمن `gunicorn` و`whitenoise`).

## 2. إعداد ملف البيئة `.env`
انسخ `.env.example` إلى `.env` وعدّل القيم:
```bash
cp .env.example .env
python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
```
ضع المفتاح المولّد في `DJANGO_SECRET_KEY`، واضبط `DJANGO_DEBUG=False` و`DJANGO_ALLOWED_HOSTS` و`DJANGO_CSRF_TRUSTED_ORIGINS`.

## 3. التجهيز وتشغيل الخادم
```bash
pip install -r requirements.txt
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py check --deploy
gunicorn FishFactory.wsgi:application --bind 0.0.0.0:8000 --workers 3 --timeout 60
```

## 4. خدمة مزامنة أسعار الصرف (عملية خلفية مستقلة)
```bash
python manage.py run_exchange_rate_scheduler
```

## 5. فحص الجاهزية (Healthcheck)
- المسار `/healthz/` يتحقق من الاتصال بقاعدة البيانات ويعيد `200 OK` (`{"status": "ok", "database": "ok"}`).

## 6. التشغيل عبر Docker
```bash
docker build -t fishfactory-erp .
docker run -d -p 8000:8000 --env-file .env -v fishfactory_data:/var/data/fishfactory fishfactory-erp
```
(مع ضبط `DJANGO_SQLITE_PATH=/var/data/fishfactory/db.sqlite3` في `.env` لحفظ قاعدة البيانات).
