"""Database Semantic Layer mapping FishFactory business meaning & multilingual aliases to actual models."""

from __future__ import annotations

from assistant.services.schema_registry import get_live_schema

# Verified business meanings, Arabic/Egyptian/English aliases, preferred display fields, and rules.
MODEL_SEMANTICS: dict[str, dict] = {
    "catalog.FishSpecies": {
        "meaning_ar": "أنواع الأسماك الأساسية المسجلة في المصنع.",
        "aliases": ["نوع سمك", "انواع السمك", "سمك", "السمك", "fish", "species"],
        "display_fields": ["name_ar", "name_en", "code"],
        "rules": ["كل صنف سمك يرتبط بمقاسات عبر FishSize."],
    },
    "catalog.Product": {
        "meaning_ar": "المنتج النهائي (نوع سمك + مقاس + درجة جودة) ويحمل سعر البيع وسعر الشراء المعتمدين حالياً.",
        "aliases": ["منتج", "منتجات", "صنف", "اصناف", "سعر البيع", "سعر الشراء", "product", "selling price", "purchase price"],
        "display_fields": ["code", "selling_price", "purchase_price", "net_weight_per_box"],
        "rules": [
            "سعر البيع الحالي مصدره الوحيد Product.selling_price ولا يُخلط بـ purchase_price.",
            "سعر البيع التاريخي في الفواتير السابقة يُحفظ في SalesInvoiceItem.unit_price.",
        ],
    },
    "catalog.ProductSellingPriceHistory": {
        "meaning_ar": "سجل التغيّرات التاريخية لأسعار بيع المنتجات.",
        "aliases": ["تاريخ الاسعار", "سجل الاسعار", "سعر تاريخي", "price history"],
        "display_fields": ["product", "price", "recorded_at"],
        "rules": ["آخر سجل مرتّب بـ recorded_at يمثل آخر سعر بيع تاريخي مسجل."],
    },
    "catalog.StorageLocation": {
        "meaning_ar": "هرم مواقع التخزين: غرف التبريد، الفريزرات، الصفوف، الأرفف، والمواضع.",
        "aliases": ["غرفه تبريد", "غرف التبريد", "تلاجه", "تلاجات", "ثلاجات", "فريزر", "فريزرات", "موقع تخزين", "cold room", "freezer", "storage"],
        "display_fields": ["name", "code", "location_type", "parent"],
        "rules": ["يمكن ربط الغرفة الأب بالمواقع التابعة عبر parent."],
    },
    "catalog.Currency": {
        "meaning_ar": "العملات المستخدمة في الفواتير والتسعير (مع عملة أساسية واحدة is_base_currency=True).",
        "aliases": ["عمله", "عملات", "currency", "omr", "usd"],
        "display_fields": ["code", "name_ar", "is_base_currency"],
        "rules": ["يمنع جمع مبالغ بعملات مختلفة دون تجميع أو تحويل صريح."],
    },
    "inventory.StockLot": {
        "meaning_ar": "البالتة (لوط المخزون) الناتجة عن دفعة إنتاج واحدة، بحالتها (AVAILABLE / QUARANTINE / BLOCKED).",
        "aliases": ["بالته", "بالتات", "لوط", "لوطات", "pallet", "lot"],
        "display_fields": ["lot_code", "status", "quantity_produced", "box_count", "produced_at"],
        "rules": ["الصرف للبيع مسموح فقط للبالتات بحالة AVAILABLE."],
    },
    "inventory.StockBalance": {
        "meaning_ar": "الرصيد الفعلي الحالي (quantity_on_hand) لكل بالتة داخل موقع تخزين محدد.",
        "aliases": ["مخزون", "رصيد", "الموجود", "متاح", "stock", "inventory", "balance"],
        "display_fields": ["stock_lot", "storage_location", "quantity_on_hand"],
        "rules": ["الرصيد النشط هو quantity_on_hand > 0؛ يُمنع الرصيد السالب."],
    },
    "inventory.StockMovement": {
        "meaning_ar": "دفتر حركات المخزون غير القابل للحذف (استلام، إنتاج، تحويل، صرف بيع، عكس حركة).",
        "aliases": ["حركه مخزون", "حركات المخزون", "تحويل", "صرف", "movement", "transfer"],
        "display_fields": ["movement_type", "quantity", "from_location", "to_location", "occurred_at"],
        "rules": ["السجل append-only والتصحيح يتم بحركة REVERSAL."],
    },
    "inventory.ProductionBatch": {
        "meaning_ar": "دفعة/تشغيلة الإنتاج والتجميد التي تحوّل مدخلات الجودة إلى بالتات مخزنية.",
        "aliases": ["انتاج", "تشغيله", "دفعه انتاج", "تجميد", "production", "batch"],
        "display_fields": ["batch_code", "status", "started_at", "waste_quantity"],
        "rules": ["الدفعة المكتملة COMPLETED تُقفل ضد التعديل."],
    },
    "receiving.ReceivingBatch": {
        "meaning_ar": "دفعة استلام الأسماك من المورّد أو رحلة الصيد.",
        "aliases": ["استلام", "دفعه استلام", "شحنه", "توريد", "receiving", "shipment"],
        "display_fields": ["batch_code", "supplier", "received_at", "status"],
        "rules": ["ترتبط بفحص الجودة قبل دخولها الإنتاج."],
    },
    "receiving.QualityInspectionItem": {
        "meaning_ar": "تفاصيل فحص الجودة لكل صنف: مستلم، مقبول، مرفوض، وهالك.",
        "aliases": ["جوده", "فحص", "فرز", "مقبول", "مرفوض", "هالك", "quality", "inspection"],
        "display_fields": ["received_quantity", "accepted_quantity", "rejected_quantity", "waste_quantity"],
        "rules": ["الكمية المقبولة فقط هي الصالحة للإنتاج."],
    },
    "parties.Customer": {
        "meaning_ar": "العملاء بثلاثة تصنيفات: عملاء مبيعات (محلي/دولي)، شركات الهارس، وشركات التجميد.",
        "aliases": ["عميل", "عملاء", "شركه", "شركات", "هارس", "تجميد", "customer", "client"],
        "display_fields": ["name", "customer_segment", "customer_type"],
        "rules": ["فواتير الهارس والتجميد تُدار في ManualCompanyInvoice ولا تخصم من الثلاجات."],
    },
    "parties.Supplier": {
        "meaning_ar": "الموردون (سيارات الحج سعيد الغلاني ومورّدون من الخارج).",
        "aliases": ["مورد", "موردين", "supplier", "vendor"],
        "display_fields": ["name", "source_type", "is_active"],
        "rules": ["يرتبطون بدفعات وفواتير الاستلام."],
    },
    "sales.SalesInvoice": {
        "meaning_ar": "فواتير البيع والتصدير الرسمية (تسحب من الثلاجات عند الصرف).",
        "aliases": ["فاتوره بيع", "فواتير بيع", "مبيعات", "اجل", "sales invoice", "sales"],
        "display_fields": ["invoice_number", "customer", "currency", "total_amount", "paid_amount", "status"],
        "rules": ["المتبقي = total_amount - paid_amount؛ الفواتير المعتمدة غير المصروفة تمثل حجز كميات."],
    },
    "sales.ManualCompanyInvoice": {
        "meaning_ar": "فواتير يدوية لشركات الهارس (الهالك) وشركات التجميد (من البحر مباشرة).",
        "aliases": ["فواتير الهارس", "فواتير التجميد", "فاتوره يدويه", "manual invoice"],
        "display_fields": ["invoice_number", "customer", "currency", "total_amount", "paid_amount"],
        "rules": ["لا تخصم من رصيد الثلاجات."],
    },
    "hr.Employee": {
        "meaning_ar": "بيانات العمال والموظفين وتوزيعهم على الأقسام وأنظمة الراتب.",
        "aliases": ["عامل", "عمال", "موظف", "موظفين", "employee", "worker", "staff"],
        "display_fields": ["name", "department", "salary_mode", "is_active"],
        "rules": ["البيانات متاحة للمديرين والمشرفين فقط."],
    },
    "hr.AttendanceRecord": {
        "meaning_ar": "سجل الحضور والانصراف والغياب والتأخير والإجازات.",
        "aliases": ["حضور", "انصراف", "غياب", "تاخير", "attendance", "absent"],
        "display_fields": ["employee", "date", "status"],
        "rules": ["يُستخدم لحساب حصة الاستلام اليومية بالتساوي على الحاضرين."],
    },
    "core.FactoryCostEntry": {
        "meaning_ar": "مصروفات وتكاليف وأصول المصنع التشغيلية (منفصلة عن الموارد البشرية).",
        "aliases": ["تكاليف", "مصروفات", "اصول", "اثاث", "كهرباء", "cost", "expense", "asset"],
        "display_fields": ["title", "category", "amount", "payment_status"],
        "rules": [
            "تُفصل عن كشوف رواتب الموارد البشرية.",
            "يجب التصفية الدقيقة بـ category وcost_group (ASSETS/DAILY/MONTHLY/MATERIALS) وtitle قبل حساب الإجمالي.",
            "لا يُعرض إجمالي كل التكاليف عندما يطلب المستخدم تصنيفاً فرعياً محدداً (مثل الأثاث أو المكاتب أو معدات التجميد).",
        ],
    },
}


def get_semantic_coverage_report() -> dict:
    """Compare live introspected schema against MODEL_SEMANTICS to flag gaps."""
    schema = get_live_schema()
    entities = schema.get("entities") or {}
    covered = []
    missing_semantics = []
    outdated_semantics = []

    for label, meta in sorted(entities.items()):
        sem = MODEL_SEMANTICS.get(label)
        if sem:
            covered.append({
                "label": label,
                "verbose_name": meta["verbose_name"],
                "fields_count": len(meta["fields"]),
                "relations_count": len(meta["forward_relations"]) + len(meta["reverse_relations"]),
                "meaning_ar": sem["meaning_ar"],
                "rules_count": len(sem.get("rules", ())),
            })
        elif not meta.get("sensitive"):
            missing_semantics.append({
                "label": label,
                "verbose_name": meta["verbose_name"],
                "fields_count": len(meta["fields"]),
            })

    for sem_label in sorted(MODEL_SEMANTICS.keys()):
        if sem_label not in entities:
            outdated_semantics.append(sem_label)

    return {
        "fingerprint": schema["fingerprint"],
        "stats": schema["stats"],
        "covered_models": covered,
        "covered_count": len(covered),
        "missing_semantics": missing_semantics,
        "outdated_semantics": outdated_semantics,
    }
