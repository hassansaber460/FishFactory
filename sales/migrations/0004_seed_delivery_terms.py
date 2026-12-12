from django.db import migrations


DEFAULT_DELIVERY_TERMS = [
    ("COLD_CHAIN_18", "نقل مبرد مستمر بدرجة -18° مئوية أو أقل حتى التسليم", 1),
    ("VET_HEALTH_CERT", "تقديم شهادة الصحة البيطرية وشهادة المنشأ مع الشحنة", 2),
    ("FACTORY_GATE_EXW", "التسليم في بوابة ثلاجات المصنع (EXW) مع معاينة المشتري عند التحميل", 3),
    ("EXPORT_PACKAGING", "تغليف مصدّر محكم مطابق لبيانات اللوط وتاريخ الصلاحية", 4),
    ("PRE_DISPATCH_PAY", "استيفاء الدفع أو الضمان المالي قبل خروج الشحنة", 5),
]


def seed_terms(apps, schema_editor):
    DeliveryTerm = apps.get_model("sales", "DeliveryTerm")
    for code, name_ar, order in DEFAULT_DELIVERY_TERMS:
        DeliveryTerm.objects.get_or_create(
            code=code,
            defaults={
                "name_ar": name_ar,
                "sort_order": order,
                "is_active": True,
            },
        )


def unseed_terms(apps, schema_editor):
    DeliveryTerm = apps.get_model("sales", "DeliveryTerm")
    DeliveryTerm.objects.filter(
        code__in=[code for code, _, _ in DEFAULT_DELIVERY_TERMS]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0003_deliveryterm_salesinvoiceitem_stock_lot_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_terms, unseed_terms),
    ]
