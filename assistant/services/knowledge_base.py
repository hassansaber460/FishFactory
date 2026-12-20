"""Codebase-accurate System Knowledge Base & Missing Feature Catalog for FishFactory."""

from __future__ import annotations

from django.urls import reverse

# Verified guides matching actual FishFactory URLs, models, and workflows.
SYSTEM_GUIDES = [
    {
        "key": "add_supplier",
        "keywords": ("تسجيل مورد", "اضافه مورد", "مورد جديد", "انشاء مورد", "register supplier", "new supplier", "add supplier", "create supplier"),
        "url_name": "parties:supplier_create",
        "title_ar": "خطوات تسجيل مورّد جديد",
        "title_en": "How to Register a New Supplier",
        "steps_ar": [
            "افتح القائمة الجانبية ← **الشركاء والإعدادات** ← **الموردون** (أو اضغط الرابط أدناه).",
            "اضغط زر **+ إضافة مورّد جديد**.",
            "أدخل الحقول المطلوبة: **كود المورّد** (`code`)، **الاسم** (`name`)، **مصدر التوريد** (`سيارات الحج سعيد الغلاني` أو `مورّد من الخارج`).",
            "يمكنك إضافة بيانات اختيارية مثل الهاتف والعنوان وحالة النشاط (`is_active`).",
            "اضغط **حفظ** لتسجيل المورّد فوراً في النظام وإتاحته في قسم الاستلام.",
        ],
        "steps_en": [
            "Open the sidebar → **Partners & Settings** → **Suppliers** (or click the link below).",
            "Click **+ Add New Supplier**.",
            "Fill in required fields: **Supplier Code** (`code`), **Name** (`name`), and **Source Type** (`FISHING_TRIP` or `SUPPLIER`).",
            "Optionally fill in phone, address, and active status.",
            "Click **Save**. The supplier is immediately available in Receiving.",
        ],
    },
    {
        "key": "receive_shipment",
        "keywords": ("استلام", "كميه مستلمه", "شحنه سمك", "دفعه استلام", "استلام سمك", "receive", "fish shipment", "receiving batch"),
        "url_name": "receiving:batch_create",
        "title_ar": "خطوات تسجيل استلام كمية سمك جديدة",
        "title_en": "How to Receive a New Fish Shipment",
        "steps_ar": [
            "افتح **الاستلام والتوريدات** ← **سجل الكميات المستلمة** (أو من لوحة المصنع ← محطة **الاستلام**).",
            "اختر **المورّد** (سيارات الحج سعيد الغلاني أو مورّد خارجي).",
            "أدخل **رقم الدفعة / المرجع**، **عدد الصناديق (BOXs)**، و**وزن الصندوق (كجم — الافتراضي 55 كجم)** ليُحسب الوزن الإجمالي تلقائياً.",
            "يمكنك إضافة رقم المركبة وتاريخ الاستلام والملاحظات.",
            "اضغط **حفظ** — بعد الحفظ يمكنك إنشاء **فاتورة استلام** مستقلة في أي وقت أو تسجيل **فحص الجودة والفرز**.",
        ],
        "steps_en": [
            "Go to **Receiving** → **Receiving Batches** (or Factory Dashboard → **Receiving** station).",
            "Select the **Supplier**.",
            "Enter the **Batch Code**, **Box Count**, and **Box Weight (kg, default 55 kg)** so total received weight is calculated.",
            "Optionally enter vehicle number, receiving timestamp, and notes.",
            "Click **Save**. You can then record a **Quality Inspection** or issue a separate **Receiving Invoice**.",
        ],
    },
    {
        "key": "quality_inspection",
        "keywords": ("فحص جوده", "الجوده", "الفرز", "فرز السمك", "quality inspection", "inspect"),
        "url_name": "receiving:inspection_create",
        "title_ar": "خطوات تسجيل فحص الجودة والفرز",
        "title_en": "How to Record a Quality Inspection",
        "steps_ar": [
            "افتح **الجودة والفرز** ← **فحوصات الجودة** (أو من داخل تفاصيل الكمية المستلمة ← **إضافة فحص جودة**).",
            "اختر **الكمية المستلمة** (`receiving_batch`)، **تاريخ الفحص**، و**درجة حرارة الوصول** (الافتراضي المثبت -35).",
            "بعد الحفظ، أضف بنود الفرز لكل نوع سمك: **الكمية المستلمة**، **المقبولة**، **المرفوضة**، و**الهالك** (يجب أن يتطابق المجموع).",
            "يُستخدم الوزن المقبول فقط لاحقاً في **دفعات الإنتاج والتجميد**.",
        ],
        "steps_en": [
            "Go to **Quality & Sorting** → **Quality Inspections** (or open a receiving batch → **Add Inspection**).",
            "Select the **Receiving Batch**, **Inspection Date**, and **Arrival Temperature**.",
            "Add species inspection items with **Received**, **Accepted**, **Rejected**, and **Waste** quantities (must balance).",
            "Accepted quantities become available inputs for **Production Batches**.",
        ],
    },
    {
        "key": "create_production_batch",
        "keywords": ("دفعه انتاج", "انشاء انتاج", "تشغيل انتاج", "تجميد", "create production", "production batch", "freezing"),
        "url_name": "inventory:batch_create",
        "title_ar": "خطوات إنشاء دفعة إنتاج وتجميد",
        "title_en": "How to Create a Production Batch",
        "steps_ar": [
            "افتح **الإنتاج والتبريد** ← **دفعات الإنتاج** ← **+ إنشاء دفعة إنتاج**.",
            "أدخل كود الدفعة وتاريخ البدء والملاحظات ثم احفظ.",
            "أضف مدخلات الإنتاج من **بنود فحص الجودة المقبولة** (مع التحقق التلقائي من عدم تجاوز الكمية المقبولة).",
            "أصدر **بالتات المخزون (`StockLot`)** محدداً المنتج وعدد الصناديق والأوزان الفعلية وموقع التخزين/الفريزر.",
            "عند الانتهاء، اضغط **إكمال الدفعة** (تُقفل الدفعة المكتملة لحماية البيانات).",
        ],
        "steps_en": [
            "Go to **Production & Cold Storage** → **Production Batches** → **+ Create Batch**.",
            "Enter the batch code, start time, and notes, then save.",
            "Add inputs from **accepted Quality Inspection Items** (the system blocks exceeding accepted quantities).",
            "Issue **Stock Lots (Pallets)** specifying the product, box count, actual weights, and freezer/storage location.",
            "When finished, click **Complete Batch** (completed batches are locked).",
        ],
    },
    {
        "key": "move_stock",
        "keywords": ("نقل مخزون", "تحويل مخزون", "بين الثلاجات", "نقل بالتة", "مواقع التخزين", "move stock", "transfer stock", "between locations", "between freezers"),
        "url_name": "inventory:transfer_create",
        "title_ar": "خطوات نقل / تحويل المخزون بين مواقع التخزين",
        "title_en": "How to Move Stock Between Storage Locations",
        "steps_ar": [
            "افتح **الإنتاج والتبريد** ← **تحويل مخزون** (أو من سجل الحركات ← **تحويل**).",
            "اختر **البالتة (`StockLot`)** المطلوب نقلها.",
            "حدد **من موقع** (`from_location`) و**إلى موقع** (`to_location`) بحيث يكونان موقعين مختلفين.",
            "أدخل **الكمية (كجم)** المطلوب نقلها (لا يمكن أن تتجاوز الرصيد المتاح في الموقع المصدر).",
            "اضغط **تنفيذ التحويل** ليُسجَّل كحركة مخزون دائمة غير قابلة للتعديل في سجل الحركات (`StockMovement`).",
        ],
        "steps_en": [
            "Go to **Production & Cold Storage** → **Transfer Stock**.",
            "Select the **Stock Lot (Pallet)** to move.",
            "Choose **From Location** and a different **To Location**.",
            "Enter the **Quantity (kg)** (cannot exceed available balance at the source location).",
            "Submit to record an immutable `TRANSFER` movement in the ledger.",
        ],
    },
    {
        "key": "create_sales_invoice",
        "keywords": ("فاتوره بيع", "انشاء فاتوره", "اصدار فاتوره", "مبيعات", "create sales invoice", "new invoice", "sales invoice"),
        "url_name": "sales:invoice_create",
        "title_ar": "خطوات إنشاء فاتورة بيع وتصدير",
        "title_en": "How to Create a Sales Invoice",
        "steps_ar": [
            "افتح **المبيعات والتقارير** ← **فواتير البيع والتصدير** ← **+ إنشاء فاتورة بيع**.",
            "أدخل: **رقم الفاتورة**، **العميل**، **نوع البيع** (محلي / تصدير)، **العملة وسعر الصرف**، **نوع السداد** (آجل / مدفوعة بالكامل)، و**التاريخ**.",
            "يمكنك **تصوير أو رفع صورة الفاتورة** مباشرة من حقل المرفق (صورة أو PDF).",
            "بعد حفظ المسودة، أضف **بنود المنتجات** و**المصروفات الإضافية** و**شروط التسليم** (اختياري).",
            "اضغط **اعتماد الفاتورة**، ثم نفّذ **الصرف من المخزون** واطبع الفاتورة شاملة **QR Code** والعلامة المائية.",
        ],
        "steps_en": [
            "Go to **Sales & Reports** → **Sales Invoices** → **+ Create Invoice**.",
            "Fill in: **Invoice Number**, **Customer**, **Sale Type** (Local/Export), **Currency & Exchange Rate**, **Payment Type** (Credit/Paid), and **Date**.",
            "Optionally upload or photograph the paper invoice via the **Attachment** field.",
            "After saving the draft, add **Line Items**, **Additional Expenses**, and optional **Delivery Terms**.",
            "Click **Approve**, then **Dispatch** from stock and print the invoice (includes **QR Code** and watermark).",
        ],
    },
    {
        "key": "special_companies",
        "keywords": ("شركات الهارس", "شركات التجميد", "فاتوره يدويه", "سمك هالك", "waste company", "freezing company", "al-haris"),
        "url_name": "parties:waste_company_list",
        "title_ar": "كيفية إدارة فواتير شركات الهارس والتجميد",
        "title_en": "How to Manage Waste Buyer & Freezing Company Invoices",
        "steps_ar": [
            "من الشريط العلوي اختر **🏢 شركات الهارس** أو **🧊 شركات التجميد**.",
            "اضغط **إنشاء فاتورة** بجانب الشركة المطلوبة — هذه الفواتير مستقلة تماماً عن البالتات والثلاجات.",
            "أدخل **عدد الصناديق** و**وزن الصندوق (الافتراضي 55 كجم)** لتُحسب الكمية (كجم) تلقائياً (الحقل مقفل لمنع الخطأ).",
            "في **شركات التجميد** يمكنك إضافة أكثر من نوع سمك في نفس الفاتورة.",
            "يمكنك رفع صورة الفاتورة، وتسجيل الدفعات الآجلة، وطباعة الفاتورة مع **QR Code**.",
        ],
        "steps_en": [
            "From the top bar, open **Waste Companies (Al-Haris)** or **Freezing Companies**.",
            "Click **Create Invoice** next to a company — these invoices are independent from pallets and cold rooms.",
            "Enter **Box Count** and **Box Weight (default 55 kg)**; total weight (kg) auto-calculates and is locked.",
            "Freezing company invoices support multiple fish items in one invoice.",
            "You can attach a photo, record credit payments, and print with a **QR Code**.",
        ],
    },
    {
        "key": "export_reports",
        "keywords": ("تصدير تقرير", "تصدير اكسل", "تصدير excel", "xlsx", "pdf", "تقرير مخزون", "export report", "export inventory", "download report"),
        "url_name": "core:data_exchange",
        "title_ar": "كيفية تصدير التقارير (XLSX / PDF)",
        "title_en": "How to Export Inventory & Factory Reports",
        "steps_ar": [
            "افتح القائمة الجانبية ← **الشركاء والإعدادات** ← **تصدير واستيراد (XLSX / PDF)**.",
            "يمكنك اختيار فترة زمنية (`من تاريخ` → `إلى تاريخ`).",
            "اختر نوع التقرير المطلوب مثل: المخزون والأرصدة، الإنتاج، الاستلام، المبيعات، تكاليف المصنع، كشف رواتب الموارد البشرية، أو سجل الحضور والانصراف.",
            "اضغط تحميل بصيغة **Excel (XLSX)** أو **PDF**.",
        ],
        "steps_en": [
            "Open sidebar → **Partners & Settings** → **Export / Import (XLSX / PDF)**.",
            "Optionally choose a date range (`From` → `To`).",
            "Select the dataset (Inventory, Production, Receiving, Sales, Factory Costs, HR Payroll, or HR Attendance).",
            "Download as **Excel (XLSX)** or **PDF**.",
        ],
    },
    {
        "key": "invoice_designs",
        "keywords": ("تصميم الفاتوره", "شكل الفاتوره", "قالب الفاتوره", "علامه مائيه", "qr", "invoice design", "invoice template", "watermark"),
        "url_name": "core:settings",
        "title_ar": "تغيير تصميم الفواتير المطبوعة والعلامة المائية",
        "title_en": "How to Change Invoice Print Designs",
        "steps_ar": [
            "افتح **الشركاء والإعدادات** ← **الإعدادات والبيانات الأساسية**.",
            "في قسم **تصميم الفواتير المطبوعة ورمز الاستجابة السريعة (QR Code)** اختر أحد التصاميم الـ 6 المتاحة.",
            "اضغط **حفظ واعتماد تصميم الفواتير** ليُطبَّق فوراً على جميع فواتير المبيعات والاستلام والهارس والتجميد مع علامة مائية وشعار المصنع وQR Code.",
        ],
        "steps_en": [
            "Open **Partners & Settings** → **Settings & Master Data**.",
            "In **Invoice Print Design & QR Code**, choose one of the 6 templates.",
            "Click **Save** to apply it immediately across Sales, Receiving, Waste Buyer, and Freezing invoices.",
        ],
    },
    {
        "key": "hr_guide",
        "keywords": ("موارد بشريه", "حضور وانصراف", "رواتب", "كومشن", "سلف", "موظف", "hr", "attendance", "payroll", "employee"),
        "url_name": "hr:dashboard",
        "title_ar": "دليل نظام الموارد البشرية والرواتب",
        "title_en": "HR, Attendance & Payroll Guide",
        "steps_ar": [
            "افتح القائمة الجانبية ← **👥 الموارد البشرية**.",
            "**الأقسام والموظفون**: أضف الأقسام ووزّع الموظفين وحدد نظام الراتب (حصة الاستلام / راتب ثابت / الاثنان معاً).",
            "**دفتر الحضور والانصراف**: سجّل الحضور اليومي (حاضر / متأخر / غائب / إجازة) مع وقت الحضور والانصراف.",
            "**السلف والكومشن والخصومات**: سجّل كل نوع بشكل منفصل (كومشن، سلفة، دفعة من المرتب تحت الحساب، خصم).",
            "**الرواتب ومعادلة الاستلام**: حدد معادلة الطن (الافتراضي 1000 كجم = 0.010)، عاين الكشف، ثم اعتمده ليرحّل اختيارياً لتكاليف المصنع.",
        ],
        "steps_en": [
            "Open sidebar → **HR**.",
            "**Departments & Employees**: organize employees and choose salary mode (`RECEIVING_SHARE`, `FIXED`, or `BOTH`).",
            "**Attendance Register**: record daily status, check-in, and check-out times.",
            "**Adjustments**: record Commissions, Advances, Salary Payments on account, and Deductions separately.",
            "**Payroll**: configure the receiving formula (default 1000 kg = 0.010), preview, and approve (optionally posts to Factory Costs).",
        ],
    },
    {
        "key": "factory_costs",
        "keywords": ("تكاليف المصنع", "اصول المصنع", "كهرباء", "مصروفات المصنع", "factory costs", "assets"),
        "url_name": "core:factory_costs",
        "title_ar": "دليل حصر تكاليف وأصول المصنع",
        "title_en": "Factory Costs & Assets Guide",
        "steps_ar": [
            "افتح القائمة الجانبية ← **تكاليف وأصول المصنع**.",
            "أضف **تصنيف تكلفة جديد** (أثاث وأصول / يومية / شهرية / خامات وصناديق).",
            "سجّل الفاتورة أو المصروف مع حالة السداد (مدفوعة أو آجل) وتُرحَّل المتبقيات تلقائياً.",
        ],
        "steps_en": [
            "Open sidebar → **Factory Costs & Assets**.",
            "Add a **Cost Category** (Assets, Daily, Monthly, or Materials/Boxes).",
            "Record entries with payment status (`PAID` or `CREDIT`).",
        ],
    },
    {
        "key": "cold_storage_3d",
        "keywords": ("جوله ثلاثيه", "3d", "ثلاثي الابعاد", "three", "cold storage 3d"),
        "url_name": "inventory:cold_storage_3d",
        "title_ar": "استخدام جولة المصنع ثلاثية الأبعاد (3D)",
        "title_en": "Using the 3D Factory Tour",
        "steps_ar": [
            "افتح القائمة الجانبية ← **جولة المصنع 3D** لاستعراض غرف التبريد والفريزرات والمواضع بصرياً.",
            "يمكنك النقر على الفريزرات واللوطات لمراجعة الأرصدة والحالات مباشرة.",
        ],
        "steps_en": [
            "Open sidebar → **3D Factory Tour** to visually inspect cold rooms, freezers, and storage slots.",
        ],
    },
]

# Genuine missing features verified against the codebase.
MISSING_FEATURES = [
    {
        "keywords": ("واتساب", "whatsapp", "رسائل نصيه", "sms", "otp", "ارسال ايميل تلقائي", "email notification", "smtp"),
        "name_ar": "إرسال إشعارات أو فواتير تلقائية عبر WhatsApp / SMS / البريد الإلكتروني",
        "name_en": "Automated WhatsApp / SMS / Email notifications",
    },
    {
        "keywords": ("باركود", "barcode scanner", "ماسح باركود", "تطبيق جوال", "mobile app", "android app", "ios app"),
        "name_ar": "تطبيق جوال أصلي (Android/iOS) أو نظام مسح باركود مدمج للجرد السريع",
        "name_en": "Native mobile app or built-in barcode scanner module",
    },
    {
        "keywords": ("بصمه", "جهاز البصمه", "fingerprint", "biometric", "zkteco"),
        "name_ar": "الربط المباشر مع جهاز البصمة للحضور والانصراف",
        "name_en": "Direct biometric fingerprint device integration",
    },
    {
        "keywords": ("فاتوره الكترونيه", "الضريبه", "هيئه الضرائب", "zatca", "e-invoicing", "tax authority api"),
        "name_ar": "الربط الحكومي مع منظومة الفاتورة الإلكترونية أو هيئة الضرائب",
        "name_en": "Government e-invoicing / tax authority API integration",
    },
    {
        "keywords": ("gps", "تتبع السيارات", "تتبع الشاحنات", "خرائط", "tracking trucks", "fleet tracking"),
        "name_ar": "تتبع شاحنات وسيارات الموردين عبر GPS لحظياً",
        "name_en": "Real-time GPS vehicle/truck tracking",
    },
    {
        "keywords": ("دفع الكتروني", "فيزا", "ماستركارد", "payment gateway", "stripe", "paypal", "wps", "تحويل بنكي تلقائي"),
        "name_ar": "بوابة دفع إلكتروني أو تحويل رواتب بنكي تلقائي (WPS)",
        "name_en": "Online payment gateway or automated bank payroll (WPS)",
    },
    {
        "keywords": ("توقع الطلب", "تنبؤ بالمبيعات", "demand forecasting", "sales prediction", "machine learning"),
        "name_ar": "التنبؤ بالطلب أو المبيعات باستخدام نماذج تعلّم آلي",
        "name_en": "ML-based demand or sales forecasting",
    },
    {
        "keywords": ("قيود يوميه", "شجره حسابات", "ميزانيه عموميه", "قائمه دخل", "chart of accounts", "general ledger", "balance sheet", "income statement", "journal entry"),
        "name_ar": "نظام محاسبة عامة متكامل (شجرة حسابات، قيود يومية، ميزانية عمومية)",
        "name_en": "Full double-entry General Ledger / Chart of Accounts / Balance Sheet",
    },
]


def safe_url(url_name: str) -> str:
    try:
        return reverse(url_name)
    except Exception:
        return ""


def find_system_guide(norm_text: str) -> dict | None:
    best = None
    best_score = 0
    for guide in SYSTEM_GUIDES:
        score = sum(len(k) for k in guide["keywords"] if k in norm_text)
        if score > best_score:
            best_score = score
            best = guide
    if best and best_score >= 2:
        return {**best, "url": safe_url(best["url_name"])}
    return None


def find_missing_feature(norm_text: str) -> dict | None:
    for feat in MISSING_FEATURES:
        if any(k in norm_text for k in feat["keywords"]):
            return feat
    return None


def render_guide_response(guide: dict, lang: str = "ar") -> str:
    if lang == "en":
        steps = "\n".join(f"{i}. {s}" for i, s in enumerate(guide["steps_en"], 1))
        link = f"\n\nDirect link: {guide['url']}" if guide.get("url") else ""
        return f"**{guide['title_en']}**\n\n{steps}{link}"
    steps = "\n".join(f"{i}. {s}" for i, s in enumerate(guide["steps_ar"], 1))
    link = f"\n\n🔗 الرابط المباشر: `{guide['url']}`" if guide.get("url") else ""
    return f"**{guide['title_ar']}**\n\n{steps}{link}"


def render_missing_feature_response(feature: dict, lang: str = "ar") -> str:
    if lang == "en":
        return (
            f"The requested feature (**{feature['name_en']}**) is **not currently implemented** in FishFactory.\n\n"
            "I cannot provide steps for a feature that does not exist in the system. "
            "Please contact the **FishFactory developer** to request its implementation."
        )
    return (
        f"الميزة المطلوبة (**{feature['name_ar']}**) **غير مُنفَّذة حالياً** في نظام FishFactory.\n\n"
        "لا يمكنني تقديم مسارات أو خطوات لميزة غير موجودة فعلياً في النظام. "
        "يرجى **التواصل مع مطوّر نظام FishFactory** لطلب إضافتها وتنفيذها."
    )
