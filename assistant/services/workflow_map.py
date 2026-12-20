"""Codebase-accurate workflow route map for safe READ-ONLY navigation & action guidance.

Every URL is resolved dynamically via Django reverse() so links never drift from urls.py.
"""

from __future__ import annotations

from django.urls import reverse

# entity -> route metadata
WORKFLOW_MAP: dict[str, dict] = {
    "receiving": {
        "label_ar": "دفعة استلام جديدة",
        "label_en": "New Receiving Batch",
        "list_label_ar": "صفحة سجل الكميات المستلمة",
        "list_label_en": "Receiving Batches Page",
        "create_url": "receiving:batch_create",
        "list_url": "receiving:batch_list",
        "next_steps_ar": "بعد فتح الصفحة، اختر المورّد وأدخل عدد الصناديق ووزن الصندوق (الافتراضي 55 كجم) وبيانات الشحنة ثم اضغط حفظ.",
        "next_steps_en": "After opening the page, select the supplier, enter box count and box weight (default 55 kg), then click Save.",
    },
    "quality": {
        "label_ar": "فحص جودة جديد",
        "label_en": "New Quality Inspection",
        "list_label_ar": "صفحة فحوصات الجودة والفرز",
        "list_label_en": "Quality Inspections Page",
        "create_url": "receiving:inspection_create",
        "list_url": "receiving:inspection_list",
        "next_steps_ar": "بعد فتح الصفحة، اختر الكمية المستلمة وتاريخ الفحص ثم أضف بنود الفرز (المقبول / المرفوض / الهالك).",
        "next_steps_en": "Select the receiving batch and inspection date, then record accepted, rejected, and waste quantities.",
    },
    "production": {
        "label_ar": "دفعة إنتاج وتجميد جديدة",
        "label_en": "New Production Batch",
        "list_label_ar": "صفحة دفعات الإنتاج",
        "list_label_en": "Production Batches Page",
        "create_url": "inventory:batch_create",
        "list_url": "inventory:batch_list",
        "next_steps_ar": "بعد فتح الصفحة، أدخل كود الدفعة وتاريخ البدء ثم أضف مدخلات الإنتاج من فحوصات الجودة المقبولة وأصدر البالتات.",
        "next_steps_en": "Enter the batch code and start date, add accepted inspection inputs, and issue stock lots (pallets).",
    },
    "stock_movement": {
        "label_ar": "تحويل / نقل مخزون بين المواقع",
        "label_en": "Stock Transfer",
        "list_label_ar": "سجل حركات المخزون",
        "list_label_en": "Stock Movements Ledger",
        "create_url": "inventory:transfer_create",
        "list_url": "inventory:movement_list",
        "next_steps_ar": "اختر البالتة، والموقع المصدر، والموقع الوجهة، والكمية (كجم) لتسجيل حركة التحويل.",
        "next_steps_en": "Select the stock lot, source location, destination location, and quantity (kg) to execute the transfer.",
    },
    "inventory": {
        "label_ar": "أرصدة وبالتات المخزون",
        "label_en": "Inventory Balances",
        "list_label_ar": "صفحة أرصدة المخزون",
        "list_label_en": "Inventory Balances Page",
        "create_url": "inventory:transfer_create",
        "list_url": "inventory:balance_list",
        "next_steps_ar": "يمكنك استعراض الأرصدة المتاحة حسب البالتة والموقع وتنفيذ التحويلات من داخل قسم المخزون.",
        "next_steps_en": "Review balances by pallet and storage location or execute stock transfers from the Inventory section.",
    },
    "frozen_stock": {
        "label_ar": "أرصدة المخزون المجمد والفريزرات",
        "label_en": "Cold Storage & Freezers",
        "list_label_ar": "صفحة الفريزرات وغرف التبريد",
        "list_label_en": "Freezers & Cold Storage Page",
        "create_url": "inventory:batch_create",
        "list_url": "inventory:balance_list",
        "next_steps_ar": "يمكنك مراجعة البالتات المجمدة وأرصدتها الفعلية داخل الفريزرات من هذه الصفحة.",
        "next_steps_en": "Inspect frozen pallets and their on-hand balances across cold rooms and freezers.",
    },
    "storage_location": {
        "label_ar": "إضافة موقع تخزين / فريزر",
        "label_en": "Add Storage Location",
        "list_label_ar": "صفحة مواقع التخزين والتجميد",
        "list_label_en": "Storage Locations Page",
        "create_url": "catalog:storage_location_create",
        "list_url": "catalog:storage_location_list",
        "next_steps_ar": "أدخل كود الموقع واسمه ونوعه (فريزر / غرفة تبريد / صف / حامل / رف) ثم اضغط حفظ.",
        "next_steps_en": "Enter location code, name, and type, then click Save.",
    },
    "sales_invoice": {
        "label_ar": "إنشاء فاتورة بيع جديدة",
        "label_en": "Create New Sales Invoice",
        "list_label_ar": "صفحة فواتير البيع والتصدير",
        "list_label_en": "Sales Invoices Page",
        "create_url": "sales:invoice_create",
        "list_url": "sales:invoice_list",
        "next_steps_ar": "أدخل رقم الفاتورة والعميل والعملة ونوع السداد، ويمكنك إرفاق صورة الفاتورة، ثم أضف البنود واعتمد الفاتورة.",
        "next_steps_en": "Enter invoice number, customer, currency, and payment type (plus optional photo), then add line items and approve.",
    },
    "special_company": {
        "label_ar": "فواتير شركات الهارس والتجميد",
        "label_en": "Waste Buyer & Freezing Company Invoices",
        "list_label_ar": "سجل شركات الهارس",
        "list_label_en": "Waste Companies Registry",
        "create_url": "parties:waste_company_list",
        "list_url": "parties:freezing_company_list",
        "next_steps_ar": "افتح سجل شركات الهارس أو شركات التجميد واضغط «إنشاء فاتورة» بجانب الشركة المطلوبة.",
        "next_steps_en": "Open the Waste Buyer or Freezing Company registry and click Create Invoice next to the company.",
    },
    "supplier": {
        "label_ar": "إضافة مورّد جديد",
        "label_en": "Register New Supplier",
        "list_label_ar": "صفحة الموردين",
        "list_label_en": "Suppliers Page",
        "create_url": "parties:supplier_create",
        "list_url": "parties:supplier_list",
        "next_steps_ar": "أدخل كود المورّد واسمه ونوع التوريد (سيارات الحج سعيد الغلاني أو مورّد من الخارج) ثم اضغط حفظ.",
        "next_steps_en": "Enter supplier code, name, and source type, then click Save.",
    },
    "customer": {
        "label_ar": "إضافة عميل جديد",
        "label_en": "Register New Customer",
        "list_label_ar": "صفحة العملاء",
        "list_label_en": "Customers Page",
        "create_url": "parties:customer_create",
        "list_url": "parties:customer_list",
        "next_steps_ar": "أدخل كود العميل واسمه ونوعه (محلي/تصدير) وتصنيفه والعملة الافتراضية ثم اضغط حفظ.",
        "next_steps_en": "Enter customer code, name, type, segment, and default currency, then click Save.",
    },
    "employee": {
        "label_ar": "إدارة الموظفين والعمال",
        "label_en": "Employees Management",
        "list_label_ar": "صفحة الموظفين والعمال",
        "list_label_en": "Employees Page",
        "create_url": "hr:employees",
        "list_url": "hr:employees",
        "next_steps_ar": "من داخل صفحة الموظفين يمكنك إضافة موظف جديد وتحديد القسم ونظام الراتب أو تعديل بيانات أي موظف.",
        "next_steps_en": "Add a new employee, assign a department and salary mode, or edit existing employees from this page.",
    },
    "department": {
        "label_ar": "إدارة أقسام المصنع",
        "label_en": "Departments Management",
        "list_label_ar": "صفحة الأقسام",
        "list_label_en": "Departments Page",
        "create_url": "hr:departments",
        "list_url": "hr:departments",
        "next_steps_ar": "أضف كود القسم واسمه ووصفه أو عدّل حالة تفعيل الأقسام من هذه الصفحة.",
        "next_steps_en": "Add or manage factory departments from this page.",
    },
    "attendance": {
        "label_ar": "دفتر الحضور والانصراف",
        "label_en": "Attendance Register",
        "list_label_ar": "صفحة دفتر الحضور والانصراف",
        "list_label_en": "Attendance Register Page",
        "create_url": "hr:attendance",
        "list_url": "hr:attendance",
        "next_steps_ar": "اختر التاريخ وسجّل حالة كل موظف (حاضر/متأخر/غائب/إجازة) مع أوقات الحضور والانصراف ثم اضغط حفظ.",
        "next_steps_en": "Select the date, mark each worker's status and check-in/out times, and click Save.",
    },
    "payroll": {
        "label_ar": "الرواتب ومعادلة الاستلام",
        "label_en": "Payroll & Formula",
        "list_label_ar": "صفحة الرواتب ومعادلة الاستلام",
        "list_label_en": "Payroll Page",
        "create_url": "hr:payroll",
        "list_url": "hr:payroll",
        "next_steps_ar": "حدد الفترة الزمنية أو عدّل معادلة الطن، ثم عاين الكشف واعتمده عند المراجعة.",
        "next_steps_en": "Choose the date range or update the receiving formula, preview, and approve the payroll run.",
    },
    "factory_cost": {
        "label_ar": "تسجيل تكلفة / أصل مصنع",
        "label_en": "Record Factory Cost / Asset",
        "list_label_ar": "صفحة تكاليف وأصول المصنع",
        "list_label_en": "Factory Costs Page",
        "create_url": "core:factory_costs",
        "list_url": "core:factory_costs",
        "next_steps_ar": "افتح الصفحة وسجّل التصنيف أو بند التكلفة مع الكمية والمبلغ وحالة السداد.",
        "next_steps_en": "Open the page to add a cost category or record a factory cost/asset entry.",
    },
    "catalog": {
        "label_ar": "إضافة منتج نهائي",
        "label_en": "Add New Product",
        "list_label_ar": "صفحة دليل المنتجات",
        "list_label_en": "Products Catalog Page",
        "create_url": "catalog:product_create",
        "list_url": "catalog:product_list",
        "next_steps_ar": "اختر نوع السمك والحجم ودرجة الجودة وصافي وزن الصندوق وسعر البيع ثم احفظ.",
        "next_steps_en": "Select species, size, grade, net box weight, and selling price, then click Save.",
    },
    "report": {
        "label_ar": "مركز التقارير والتصدير",
        "label_en": "Reports & Exports Center",
        "list_label_ar": "صفحة تصدير التقارير (XLSX / PDF)",
        "list_label_en": "Export Center Page",
        "create_url": "core:data_exchange",
        "list_url": "core:data_exchange",
        "next_steps_ar": "اختر الفترة الزمنية ونوع التقرير وحمّله بصيغة Excel أو PDF.",
        "next_steps_en": "Choose a date range and dataset, then download XLSX or PDF.",
    },
}


def _safe_reverse(url_name: str | None) -> str:
    if not url_name:
        return ""
    try:
        return reverse(url_name)
    except Exception:
        return ""


def build_workflow_response(intent: str, entity: str | None, lang: str = "ar", user=None) -> str:
    meta = WORKFLOW_MAP.get(entity or "")
    if not meta:
        if lang == "en":
            return (
                "The assistant operates in **read-only mode** and cannot modify records directly.\n\n"
                "Please specify which section you want to open or update (e.g., receiving, quality, production, sales, suppliers, or HR)."
            )
        return (
            "يعمل المساعد في وضع **القراءة فقط** ولا يقوم بإنشاء أو تعديل أو حذف السجلات مباشرة.\n\n"
            "حدد القسم المطلوب (مثل: الاستلام، الجودة، الإنتاج، المبيعات، الموردين، أو الموارد البشرية) وسأعطيك الرابط المباشر فوراً."
        )

    if meta.get("superuser_only") and not bool(getattr(user, "is_superuser", False)):
        return (
            "هذه الصفحة موجودة في النظام ولكنها **مقيدة بصلاحية المشرف العام (Superuser) فقط**."
            if lang == "ar"
            else "This page exists in FishFactory, but access is **restricted to Superuser accounts only**."
        )

    create_url = _safe_reverse(meta.get("create_url"))
    list_url = _safe_reverse(meta.get("list_url"))

    if intent == "CREATE_ACTION":
        if lang == "en":
            return (
                f"Certainly! I operate in **read-only mode**, so I cannot create records directly, "
                f"but you can open the page here:\n\n"
                f"[➕ {meta['label_en']}]({create_url})\n\n"
                f"{meta['next_steps_en']}"
            )
        return (
            f"بالتأكيد، يمكنك تسجيل **{meta['label_ar']}** من هنا:\n\n"
            f"[➕ إنشاء {meta['label_ar']}]({create_url})\n\n"
            f"{meta['next_steps_ar']}"
        )

    if intent == "UPDATE_ACTION":
        if lang == "en":
            return (
                f"I operate in **read-only mode** and cannot modify records through chat.\n\n"
                f"To edit an existing record, open **[{meta['list_label_en']}]({list_url})**, locate the record, and click **Edit**."
            )
        return (
            f"يعمل المساعد في وضع **القراءة فقط** ولا يعدّل السجلات من خلال المحادثة.\n\n"
            f"لتعديل سجل موجود، افتح **[{meta['list_label_ar']}]({list_url})**، ثم اختر السجل المطلوب واضغط زر **تعديل**."
        )

    if intent == "DELETE_ACTION":
        if lang == "en":
            return (
                f"For safety, the AI Assistant is **read-only** and cannot delete any business records.\n\n"
                f"If you are authorized to delete a record, open **[{meta['list_label_en']}]({list_url})** and use the controlled delete action on the specific record."
            )
        return (
            f"لأسباب أمنية، يعمل المساعد في وضع **القراءة فقط** ولا يمكنه حذف أي سجلات من خلال المحادثة.\n\n"
            f"إذا كنت مخوّلاً بالحذف، افتح **[{meta['list_label_ar']}]({list_url})** واستخدم إجراء الحذف المخصص للسجل المطلوب مع مراعاة قواعد النظام."
        )

    # NAVIGATION_REQUEST
    if lang == "en":
        return f"Here is the direct link to **[{meta['list_label_en']}]({list_url})**."
    return f"تفضل، يمكنك فتح **[{meta['list_label_ar']}]({list_url})** مباشرة من هنا."
