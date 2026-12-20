"""Semantic taxonomy (MSA Arabic, Egyptian Arabic, English) and approved tool registry."""

from __future__ import annotations

# Canonical Business Entities -> weighted synonym phrases / stems.
# Multi-word phrases score higher than single tokens.
ENTITY_SYNONYMS: dict[str, tuple[str, ...]] = {
    "employee": (
        "عدد العمال", "كم عامل", "كام عامل", "عدد الموظفين", "كم موظف", "كام موظف",
        "عامل", "عمال", "موظف", "موظفين", "شغال", "شغالين", "عماله", "قوه عامله",
        "فريق العمل", "كادر", "الناس اللي شغاله", "طقم المصنع",
        "employee", "employees", "worker", "workers", "staff", "workforce",
        "headcount", "personnel", "team", "labor", "labour",
    ),
    "attendance": (
        "حضور اليوم", "غياب اليوم", "حضر اليوم", "غاب اليوم", "متاخرين اليوم",
        "حضور", "انصراف", "غياب", "غائب", "غائبين", "حاضر", "حاضرين", "متاخر", "متاخرين",
        "تاخير", "اجازه", "اجازات", "دوام", "داوم", "داومو", "نسبه الحضور",
        "attendance", "absent", "absence", "present", "late", "leave", "shift",
        "check in", "checked in", "who came", "who is absent",
    ),
    "payroll": (
        "كشف رواتب", "كشف راتب", "معادله الاستلام", "معادله الطن", "تحت الحساب",
        "دفعه من المرتب", "دفعات تحت الحساب",
        "راتب", "رواتب", "مرتب", "مرتبات", "اجر", "اجور", "سلف", "سلفه",
        "كومشن", "كوميشن", "عموله", "حافز", "حوافز", "خصم", "خصومات", "جزاء",
        "payroll", "salary", "salaries", "wage", "wages", "advance", "advances",
        "commission", "commissions", "deduction", "deductions", "pay formula",
    ),
    "department": (
        "اقسام المصنع", "قسم", "اقسام", "اداره", "توزيع الموظفين",
        "department", "departments",
    ),
    "available_sale": (
        "متاح للبيع", "المتاح للبيع", "جاهز للبيع", "صافي المتاح",
        "available for sale", "ready for sale", "sellable", "free stock",
    ),
    "frozen_stock": (
        "سمك مجمد", "السمك المجمد", "مخزون مجمد", "بضاعه مجمده", "الكميه المجمده",
        "مجمد", "مجمده", "تجميد", "frozen", "frozen fish", "frozen stock",
    ),
    "inventory": (
        "مخزون", "رصيد", "ارصده", "بضاعه", "بالته", "بالتات", "لوط", "لوطات",
        "موجود في المخزن", "عندنا سمك", "stock", "inventory", "pallet", "pallets", "lot", "lots",
    ),
    "storage_location": (
        "غرف التبريد", "غرفه التبريد", "غرفه تبريد", "غرف تبريد",
        "مواقع التخزين", "موقع تخزين", "فريزر", "فريزرات", "الفريزر", "الفريزرات",
        "ثلاجه", "ثلاجات", "تلاجه", "تلاجات", "الثلاجه", "الثلاجات", "التلاجه", "التلاجات",
        "داخل غرفة التبريد", "جوه التلاجه", "داخل التلاجه", "داخل الفريزر", "جوه الفريزر",
        "freezer", "freezers", "cold room", "cold rooms", "cold storage",
        "storage location", "storage locations", "warehouse", "refrigerator", "fridge",
    ),
    "selling_price": (
        "سعر بيع", "سعر البيع", "سعر بيعه", "سعر بيعها", "اسعار البيع", "اسعار بيع",
        "للعميل", "للعملاء", "بيتباع بكام", "selling price", "sale price", "unit price",
    ),
    "purchase_price": (
        "سعر شراء", "سعر الشراء", "سعر شرائه", "اسعار الشراء", "اسعار شراء",
        "من المورد", "من الموردين", "بنشترى بكام", "بنشتري بكام", "purchase price", "buy price", "cost price",
    ),
    "historical_price": (
        "اخر سعر اتباع", "سجل الاسعار", "تاريخ الاسعار", "الفواتير السابقه", "السعر السابق",
        "السعر التاريخي", "historical price", "last sold price", "price history",
    ),
    "price_inquiry": (
        "اسعار السمك", "سعر السمك", "اسعار", "الاسعار", "سعر", "السعر", "بكام", "بكم",
        "price", "prices", "pricing",
    ),
    "receiving": (
        "كميه مستلمه", "كميات مستلمه", "عمليات الاستلام", "استلام", "مستلم", "مستلمه",
        "توريد", "توريدات", "استلمنا", "وصلنا سمك", "شحنه", "شحنات",
        "receiving", "received", "shipment", "shipments", "delivery", "deliveries",
    ),
    "quality": (
        "فحص الجوده", "فحوصات الجوده", "جوده", "فرز", "مقبول", "مرفوض", "مرفوضه",
        "هالك", "تالف", "توالف", "quality", "inspection", "inspections",
        "accepted", "rejected", "waste", "sorting",
    ),
    "production": (
        "دفعه انتاج", "دفعات انتاج", "انتاج", "انتجنا", "تجهيز", "تعبئه", "تشغيل",
        "production", "batch", "batches", "produced", "packing", "freezing batch",
    ),
    "stock_movement": (
        "حركه مخزون", "حركات المخزون", "سجل الحركات", "تحويل", "تحويلات", "نقل مخزون",
        "movement", "movements", "transfer", "transfers", "ledger",
    ),
    "unpaid_invoice": (
        "غير مدفوع", "غير مسدد", "فواتير اجل", "فواتير اجله", "فواتير متبقيه",
        "متبقي", "مديونيه", "ذمم", "عليه فلوس", "عليها فلوس", "لسه مدفعتش",
        "unpaid", "credit invoice", "credit invoices", "outstanding", "remaining balance", "overdue", "due",
    ),
    "special_company": (
        "شركات الهارس", "شركه الهارس", "الهارس", "الهرس", "الهاريس", "الههرس", "هارس",
        "شركات التجميد", "شركه التجميد",
        "فواتير يدويه", "سمك هالك", "waste buyer", "waste company", "waste companies",
        "freezing company", "freezing companies", "al-haris", "manual invoice",
    ),
    "sales_invoice": (
        "فاتوره بيع", "فواتير بيع", "فواتير البيع", "مبيعات", "بعنا", "ايرادات", "فواتير",
        "sales invoice", "sales invoices", "sales", "revenue", "invoices",
    ),
    "supplier": (
        "سيارات الحج سعيد", "موردين", "مورد", "الموردين", "موردين الخارج",
        "supplier", "suppliers", "vendor", "vendors",
    ),
    "customer": (
        "عملاء", "عميل", "العملاء", "زباين", "زبون", "شركات",
        "customer", "customers", "client", "clients", "buyer", "buyers",
    ),
    "catalog": (
        "كتالوج", "انواع السمك", "نوع سمك", "الاسماك", "سمك", "السمك", "منتج", "منتجات",
        "درجات الجوده", "درجه", "احجام", "حجم", "fish", "species", "product", "products",
        "grade", "grades", "size", "sizes", "catalog",
    ),
    "accounting_ref": (
        "ias 1", "ias 2", "ias 7", "ias 8", "ias 10", "ias 12", "ias 16", "ias 19", "ias 21", "ias 23",
        "ias 36", "ias 37", "ias 38", "ifrs 9", "ifrs 15", "ifrs 16", "ifrs for smes", "ifrs",
        "معيار محاسبي", "معايير المحاسبه", "قيد مزدوج", "دليل الحسابات", "ميزان المراجعه", "دفتر الاستاذ",
        "ضريبه القيمه المضافه", "ضريبه الدخل", "ضريبه الشركات", "vat عمان", "oman vat", "oman tax",
        "تقييم المخزون", "القيمه الحقيقيه للمخزون", "قيمه المخزون", "الاهلاك", "الإهلاك", "depreciation",
        "inventory valuation", "nrv", "fifo", "weighted average", "withholding tax",
    ),
    "profitability": (
        "ارباح هذا الشهر", "ربح متوقع", "الربح المتوقع", "صافي الربح", "ارباح", "الارباح",
        "ربح", "الربح", "مكسب", "اكسب", "نقطه التعادل", "التعادل", "هامش ربح", "خطه مبيعات",
        "تغطيه التكاليف", "تغطيه المصاريف", "تغطي التكاليف", "اقل مبيعات", "الحد الادني للمبيعات",
        "profit", "profits", "profitability", "net profit", "gross profit",
        "break even", "breakeven", "cover costs", "cover expenses", "minimum sales", "margin", "profit forecast", "sales plan",
    ),
    "factory_cost": (
        "تكاليف المصنع", "اصول المصنع", "تكاليف", "تكلفه", "مصروفات", "مصروف",
        "كهرباء", "مياه", "ايجار", "اثاث", "اصول", "صناديق خام", "خامات",
        "factory cost", "factory costs", "expense", "expenses", "asset", "assets", "cost", "costs",
    ),
    "report": (
        "تقرير", "تقارير", "تصدير", "اكسل", "pdf", "xlsx", "report", "reports", "export",
    ),
}

OPERATION_SYNONYMS: dict[str, tuple[str, ...]] = {
    "COUNT": (
        "كم عدد", "كام عدد", "كم", "كام", "عدد", "اجمالي عدد", "قد ايه عدد", "عندنا كام",
        "فيه كام", "فيها كام", "how many", "count", "total number", "number of", "headcount",
    ),
    "AVERAGE": (
        "متوسط", "معدل", "بالمتوسط", "average", "avg", "mean",
    ),
    "BREAKDOWN": (
        "توزيع", "تفصيل", "تصنيف", "موزعين", "موزعه", "لكل قسم", "حسب القسم",
        "حسب النوع", "على الاقسام", "علي الاقسام", "breakdown", "by department", "per department", "grouped",
    ),
    "UNPAID": (
        "غير مدفوع", "غير مسدد", "متبقي", "اجل", "اجله", "مديونيه", "ذمم",
        "unpaid", "outstanding", "remaining", "credit", "overdue",
    ),
    "LIST": (
        "اعرض", "اظهر", "هات", "قائمه", "اسماء", "من هم", "اخر", "list", "show", "display", "who", "latest",
    ),
    "SUM": (
        "مجموع", "اجمالي", "قد ايه", "كم وزن", "كم كيلو", "وزن", "رصيد", "كميه",
        "how much", "total", "sum", "amount", "weight",
    ),
}

# Predefined approved read-only query tools (also exposed to optional Ollama tool-selector).
APPROVED_TOOLS: dict[str, str] = {
    "employees_detail": "Count employees (total, active, inactive), list/breakdown by department and salary mode.",
    "attendance_detail": "Daily or period attendance counts (present, late, absent, leave, attendance rate %).",
    "payroll_detail": "Payroll formula, latest payroll run, net totals, averages, commissions, advances, salary payments, deductions.",
    "hr_summary": "Combined HR overview (active employees, present today, latest payroll run).",
    "inventory_summary": "Total stock balance on hand grouped by status and top fish species.",
    "frozen_stock": "Stock stored inside cold rooms and freezers.",
    "available_for_sale": "Physical AVAILABLE stock minus approved undispatched sales invoice quantities.",
    "stock_by_species": "Stock balance filtered by a specific fish species.",
    "locations_summary": "Cold rooms, freezers, and storage locations with stored kg.",
    "cold_storage_stock_prices": "Combined cold storage / inventory query showing exact pallets (StockLot), species, size, grade, room, available qty, unit, configured Product.selling_price, and base currency.",
    "product_prices": "Configured selling prices, purchase prices, or historical selling price records from catalog.Product and catalog.ProductSellingPriceHistory.",
    "catalog_summary": "Counts and list of fish species, sizes, grades, and products.",
    "receiving_summary": "Receiving batches count, boxes, total kg, average kg, and supplier source breakdown.",
    "quality_summary": "Quality inspections count and accepted/rejected/waste kg.",
    "production_summary": "Production batches by status, pallets produced, total kg, average kg per pallet.",
    "movements_summary": "Immutable stock movement ledger counts and kg grouped by movement type.",
    "sales_summary": "Sales invoices count (approved/draft/cancelled), total, paid, remaining, average, local vs export.",
    "unpaid_invoices": "Approved sales invoices and manual company invoices with remaining unpaid balance.",
    "special_companies_summary": "Waste buyer (Al-Haris) and freezing company manual invoices summary.",
    "party_invoices_account": "Detailed invoices and account statement (totals, paid, remaining balance per currency, and invoice table) for a specific Customer or Supplier.",
    "suppliers_summary": "Suppliers count (active, owner fleet vs external) and top suppliers by received kg.",
    "suppliers_detail": "Detailed supplier table filtered by source_type (FISHING_TRIP / SUPPLIER) or specific supplier IDs (code, name, phone, status, receiving batches).",
    "customers_summary": "Customers count grouped by segment (General, Waste Buyer, Freezing Company).",
    "costs_summary": "Factory costs & assets count, total, paid, remaining, and breakdown by group.",
    "profitability_analysis": "Integrated actual month-to-date profitability (revenue, cash collected, purchases, OpEx, CapEx, payroll), expected profit forecast from AVAILABLE stock, and sales planning scenarios (break-even, 10%, 20% margin).",
    "accounting_guidance": "Versioned IFRS, Cost Accounting, Management Accounting, Oman VAT/CIT reference lookup, IAS 2 inventory valuation proxy, and target-profit planning.",
    "reports_list": "List of available reports and XLSX/PDF exports in FishFactory.",
}
