# FishFactory AI Assistant – Comprehensive Manual Test Plan (55 Questions)

Test each question in `/assistant/` (and verify responses match actual database records).

## A. Employees & HR (7)
1. كم عدد العمال لدينا؟ → `employees_detail` (actual total/active/inactive + breakdown by department & salary mode)
2. كام موظف عندنا؟ → `employees_detail`
3. عدد الموظفين كام؟ → `employees_detail`
4. How many employees do we have? → `employees_detail` (English)
5. Give me the total number of employees. → `employees_detail` (English)
6. توزيع الموظفين على الأقسام؟ → `employees_detail`
7. كام عامل شغالين في قسم الاستلام؟ → `employees_detail` (filtered by department)

## B. Attendance & Absences (6)
8. كم عدد الحضور اليوم؟ → `attendance_detail`
9. مين غاب النهارده؟ / الغياب اليوم كام؟ → `attendance_detail`
10. نسبة الحضور هذا الشهر؟ → `attendance_detail` (this month)
11. How many workers are present today? → `attendance_detail` (English)
12. Attendance summary for last week. → `attendance_detail` (English)
13. إجمالي الإجازات أمس؟ → `attendance_detail` (yesterday)

## C. Payroll, Advances & Commissions (6)
14. ملخص الرواتب هذا الشهر؟ → `payroll_detail`
15. كام إجمالي السلف؟ → `payroll_detail`
16. معادلة الاستلام الحالية إيه؟ → `payroll_detail`
17. إجمالي الكومشن والخصومات؟ → `payroll_detail`
18. Show me the latest payroll run. → `payroll_detail` (English)
19. What is the total of salary advances? → `payroll_detail` (English)

## D. Inventory, Frozen & Follow-ups (7)
20. أعطني ملخص المخزون الحالي → `inventory_summary`
21. كم لدينا من السمك المجمد؟ → `frozen_stock`
22. كم المتاح للبيع منها؟ *(follow-up after #21)* → `available_for_sale` (uses memory)
23. How much frozen fish do we have? → `frozen_stock` (English)
24. How much of it is available for sale? *(follow-up after #23)* → `available_for_sale` (English)
25. حالة الفريزرات وغرف التبريد؟ → `locations_summary`
26. List our cold rooms and storage locations. → `locations_summary` (English)

## E. Receiving & Quality Control (6)
27. ملخص الاستلام اليوم؟ → `receiving_summary` (today)
28. استلمنا قد إيه هذا الشهر؟ → `receiving_summary` (this month)
29. How much fish did we receive last month? → `receiving_summary` (last month)
30. متوسط وزن عملية الاستلام؟ → `receiving_summary` (includes average)
31. نتائج فحص الجودة هذا الشهر؟ → `quality_summary`
32. كمية الهالك والمرفوض اليوم؟ → `quality_summary` (today)

## F. Production & Stock Movements (4)
33. دفعات الإنتاج هذا الشهر؟ → `production_summary`
34. How many production batches are in progress? → `production_summary`
35. سجل حركات المخزون اليوم؟ → `movements_summary`
36. Show stock transfers this week. → `movements_summary`

## G. Sales, Unpaid Invoices & Special Companies (6)
37. ملخص المبيعات هذا الشهر؟ → `sales_summary`
38. متوسط قيمة فاتورة البيع؟ → `sales_summary` (includes average)
39. ما الفواتير الآجلة غير المسددة؟ → `unpaid_invoices`
40. Show unpaid credit invoices. → `unpaid_invoices` (English)
41. ملخص شركات الهارس والتجميد؟ → `special_companies_summary`
42. Total revenue from sales invoices this year. → `sales_summary` (this year)

## H. Suppliers, Customers, Catalog & Costs (6)
43. كام مورد عندنا؟ → `suppliers_summary`
44. ملخص العملاء والشركات؟ → `customers_summary`
45. كم عدد أنواع الأسماك والمنتجات؟ → `catalog_summary`
46. ملخص تكاليف وأصول المصنع هذا الشهر؟ → `costs_summary`
47. مصروفات المصنع اليوم كام؟ → `costs_summary` (today)
48. What reports can I export? → `reports_list` (English)

## I. Actions, Guides, Permissions, Missing & Ambiguous (7)
49. ذكرني بتقرير المخزون يومياً → `ACTION_SCHEDULE_REPORT` (creates `ScheduledReport`)
50. جهز تقرير المبيعات وابعته للجميع → `ACTION_SEND_REPORT_NOW` (creates `ReportNotification` + XLSX/PDF links)
51. طلع لي آخر فاتورة للطباعة بسرعة → `ACTION_QUICK_INVOICE` (returns open & QR print links)
52. كيف أسجل مورّد جديد؟ → `SYSTEM_GUIDE` (step-by-step + `/parties/suppliers/create/`)
53. مراقبة النظام وسجل نشاط المستخدمين → `PERMISSION_INFO` (restricted for non-superuser)
54. هل يوجد ربط مع WhatsApp أو جهاز البصمة؟ → `MISSING_FEATURE` (directs to FishFactory developer)
55. كام عندنا؟ *(ambiguous)* → `CLARIFICATION` (asks ONE specific clarification question)
