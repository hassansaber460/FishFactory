import io
import zipfile

from datetime import datetime, timezone as dt_tz
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from catalog.tests.helpers import make_manager
from core.models import LiveUserSession, ReportNotification, UploadedSpreadsheet, UserActivityLog
from core.xlsx_export import build_xlsx_bytes
from core.xlsx_import import parse_xlsx_bytes
from parties.models import Customer


class Standalone2DDashboardTests(TestCase):
    def test_dashboard_renders_only_standalone_2d_workspace(self):
        user = make_manager()
        self.client.force_login(user)
        resp = self.client.get(reverse("core:dashboard"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn('id="f3d-workspace-panel"', html)
        self.assertNotIn('class="ff-hero-banner"', html)
        self.assertNotIn('class="stations-grid"', html)
        self.assertNotIn('مساعدك التشغيلي', html)


class XlsxExportTests(TestCase):
    def test_xlsx_exports_return_valid_zip_workbook(self):
        user = make_manager()
        self.client.force_login(user)
        for dataset in (
            "inventory",
            "production",
            "receiving",
            "sales",
            "catalog",
            "parties",
            "products_report",
            "reports",
            "all",
        ):
            resp = self.client.get(reverse("core:export_xlsx", args=[dataset]))
            self.assertEqual(resp.status_code, 200, msg=f"dataset={dataset}")
            self.assertEqual(
                resp["Content-Type"],
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            self.assertTrue(resp.content.startswith(b"PK"))
            with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
                names = set(zf.namelist())
                self.assertIn("[Content_Types].xml", names)
                self.assertIn("xl/workbook.xml", names)

    def test_pdf_exports_and_report_notification_exports(self):
        user = make_manager(username="mgr_pdf")
        self.client.force_login(user)
        for dataset in ("inventory", "sales", "products_report", "reports", "all"):
            resp = self.client.get(reverse("core:export_pdf", args=[dataset]))
            self.assertEqual(resp.status_code, 200, msg=f"pdf dataset={dataset}")
            self.assertEqual(resp["Content-Type"], "application/pdf")
            self.assertTrue(resp.content.startswith(b"%PDF"))

        notif = ReportNotification.objects.create(
            title="تقرير اختباري",
            summary_text="ملخص اختباري للتصدير",
            payload_json={
                "period_label": "اليوم",
                "detail_tables": {
                    "sample": {
                        "title": "بيانات اختبارية",
                        "headers": ["العمود", "القيمة"],
                        "rows": [["سمك", 100]],
                    }
                },
            },
        )
        r_xlsx = self.client.get(reverse("core:export_report_notification", args=[notif.pk, "xlsx"]))
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertTrue(r_xlsx.content.startswith(b"PK"))

        r_pdf = self.client.get(reverse("core:export_report_notification", args=[notif.pk, "pdf"]))
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b"%PDF"))

    @override_settings(MEDIA_ROOT="/tmp/fishfactory_test_media")
    def test_upload_any_xlsx_and_import_customers(self):
        user = make_manager(username="mgr_upload")
        self.client.force_login(user)

        xlsx_bytes = build_xlsx_bytes(
            [
                (
                    "العملاء",
                    ["الكود", "الاسم", "الدولة", "الهاتف"],
                    [["CUST-X1", "شركة البحر", "عمان", "99887766"]],
                )
            ]
        )
        uploaded = SimpleUploadedFile(
            "customers_sample.xlsx",
            xlsx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp = self.client.post(
            reverse("core:data_exchange"),
            {"action": "upload", "import_target": "customers", "xlsx_file": uploaded},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(UploadedSpreadsheet.objects.filter(original_name="customers_sample.xlsx").exists())
        self.assertTrue(Customer.objects.filter(code="CUST-X1", name="شركة البحر").exists())
        self.assertIn("شركة البحر", resp.content.decode("utf-8"))

    def test_date_range_filter_on_xlsx_and_pdf_export(self):
        user = make_manager(username="mgr_range")
        self.client.force_login(user)

        ReportNotification.objects.create(
            title="تقرير قديم جدا",
            summary_text="خارج النطاق",
            triggered_at=datetime(2025, 1, 10, 12, 0, tzinfo=dt_tz.utc),
        )
        ReportNotification.objects.create(
            title="تقرير ضمن الفترة",
            summary_text="داخل النطاق",
            triggered_at=datetime(2026, 6, 15, 12, 0, tzinfo=dt_tz.utc),
        )

        url_xlsx = reverse("core:export_xlsx", args=["reports"]) + "?date_from=2026-06-01&date_to=2026-06-30"
        resp_xlsx = self.client.get(url_xlsx)
        self.assertEqual(resp_xlsx.status_code, 200)
        sheets = parse_xlsx_bytes(resp_xlsx.content)
        notif_sheet = next(s for s in sheets if s["name"] == "إشعارات التقارير")
        flat_text = " ".join(" ".join(r) for r in notif_sheet["rows"])
        self.assertIn("تقرير ضمن الفترة", flat_text)
        self.assertNotIn("تقرير قديم جدا", flat_text)

        url_pdf = reverse("core:export_pdf", args=["reports"]) + "?date_from=2026-06-01&date_to=2026-06-30"
        resp_pdf = self.client.get(url_pdf)
        self.assertEqual(resp_pdf.status_code, 200)
        self.assertTrue(resp_pdf.content.startswith(b"%PDF"))


class ReceivingInvoiceAndStatsTests(TestCase):
    def test_quick_receive_boxs_separate_invoice_credit_and_payment(self):
        from decimal import Decimal
        from parties.models import Supplier, SupplierSourceType
        from receiving.models import ReceivingBatch, ReceivingInvoice

        user = make_manager(username="mgr_rcv_inv")
        self.client.force_login(user)

        sup_own = Supplier.objects.create(
            code="SUP-OWN-1",
            name="سفينة الدقم 1",
            source_type=SupplierSourceType.FISHING_TRIP,
            is_active=True,
        )
        self.assertEqual(sup_own.get_source_type_display(), "سيارات الحج سعيد الغلاني")

        # Step 1: Save receiving quantity (10 BOXs * 55 kg = 550 kg) without invoice
        r_rcv = self.client.post(
            reverse("inventory:cold_storage_3d_receive"),
            {
                "supplier": sup_own.pk,
                "batch_code": "استلام-اختبار-1",
                "vehicle_number": "1234 أ ب",
                "box_count": "10",
                "box_weight_kg": "55",
                "received_at": "2026-12-16T10:00",
            },
        )
        self.assertEqual(r_rcv.status_code, 200)
        rcv_data = r_rcv.json()
        self.assertTrue(rcv_data["ok"])
        batch = ReceivingBatch.objects.get(batch_code="استلام-اختبار-1")
        self.assertEqual(batch.box_count, 10)
        self.assertEqual(batch.received_weight_kg, Decimal("550.000"))

        # Step 2: Create CREDIT ReceivingInvoice later on that batch
        r_inv = self.client.post(
            reverse("inventory:cold_storage_3d_receive_invoice"),
            {
                "receiving_batch_id": batch.pk,
                "invoice_number": "RINV-TEST-1",
                "unit_price": "2",
                "payment_type": "CREDIT",
                "paid_amount": "100",
            },
        )
        self.assertEqual(r_inv.status_code, 200)
        inv_data = r_inv.json()
        self.assertTrue(inv_data["ok"])
        inv = ReceivingInvoice.objects.get(invoice_number="RINV-TEST-1")
        self.assertEqual(inv.total_weight_kg, Decimal("550.000"))
        self.assertEqual(inv.total_amount, Decimal("1100.0000"))
        self.assertEqual(inv.paid_amount, Decimal("100.0000"))
        self.assertEqual(inv.remaining_amount, Decimal("1000.0000"))

        sup_stat = inv_data["state"]["receiving_stats"]["by_supplier"][0]
        self.assertEqual(sup_stat["supplier_name"], "سفينة الدقم 1")
        self.assertEqual(sup_stat["all_kg"], "550.000")
        self.assertEqual(sup_stat["total_remaining"], "1000.000")

        # Step 3: Edit receiving quantity & invoice
        r_edit_rcv = self.client.post(
            reverse("inventory:cold_storage_3d_receive_update", args=[batch.pk]),
            {"box_count": "12", "box_weight_kg": "55", "vehicle_number": "9999"},
        )
        self.assertEqual(r_edit_rcv.status_code, 200)
        batch.refresh_from_db()
        self.assertEqual(batch.box_count, 12)
        self.assertEqual(batch.received_weight_kg, Decimal("660.000"))

        r_edit_inv = self.client.post(
            reverse("inventory:cold_storage_3d_receive_invoice_update", args=[inv.pk]),
            {
                "invoice_number": "RINV-TEST-1-EDITED",
                "total_weight_kg": "660",
                "total_amount": "1320",
                "payment_type": "CREDIT",
                "paid_amount": "320",
            },
        )
        self.assertEqual(r_edit_inv.status_code, 200)
        inv.refresh_from_db()
        self.assertEqual(inv.invoice_number, "RINV-TEST-1-EDITED")
        self.assertEqual(inv.remaining_amount, Decimal("1000.0000"))

        # Step 4: Settle remaining amount
        r_pay = self.client.post(
            reverse("inventory:cold_storage_3d_receive_invoice_payment", args=[inv.pk]),
            {"payment_type": "PAID"},
        )
        self.assertEqual(r_pay.status_code, 200)
        inv.refresh_from_db()
        self.assertEqual(inv.remaining_amount, Decimal("0.0000"))

        print_resp = self.client.get(reverse("receiving:invoice_print", args=[inv.pk]))
        self.assertEqual(print_resp.status_code, 200)
        self.assertIn("RINV-TEST-1-EDITED", print_resp.content.decode("utf-8"))
        self.assertIn("سيارات الحج سعيد الغلاني", print_resp.content.decode("utf-8"))

        # Step 5: Date-range filter on receiving stats returns only suppliers who delivered in that range
        sup_idle = Supplier.objects.create(
            code="SUP-IDLE-1",
            name="مورد بدون توريد",
            source_type=SupplierSourceType.SUPPLIER,
            is_active=True,
        )
        r_range = self.client.get(
            reverse("inventory:cold_storage_3d_receiving_stats") + "?date_from=2026-12-01&date_to=2026-12-31"
        )
        self.assertEqual(r_range.status_code, 200)
        range_sups = [x["supplier_id"] for x in r_range.json()["stats"]["by_supplier"]]
        self.assertIn(sup_own.pk, range_sups)
        self.assertNotIn(sup_idle.pk, range_sups)

    def test_receiving_batch_list_tracking_and_cascade_delete(self):
        from django.utils import timezone
        from parties.models import Supplier, SupplierSourceType
        from receiving.models import QualityInspection, ReceivingBatch

        user = make_manager(username="mgr_rcv_del")
        self.client.force_login(user)

        sup = Supplier.objects.create(
            code="SUP-DEL-1",
            name="سيارة الغلاني 2",
            source_type=SupplierSourceType.FISHING_TRIP,
            is_active=True,
        )
        batch = ReceivingBatch.objects.create(
            batch_code="RCV-DEL-1",
            supplier=sup,
            box_count=5,
            box_weight_kg=55,
            received_weight_kg=275,
            received_at=timezone.now(),
            created_by=user,
        )
        qi = QualityInspection.objects.create(
            receiving_batch=batch,
            inspection_date=timezone.now(),
            inspected_by=user,
            created_by=user,
        )

        list_resp = self.client.get(reverse("receiving:batch_list"))
        self.assertEqual(list_resp.status_code, 200)
        html = list_resp.content.decode("utf-8")
        self.assertIn("متابعة", html)
        self.assertNotIn("مسار الجودة", html)
        self.assertNotIn("مرجع رحلة الصيد", html)

        detail_resp = self.client.get(reverse("receiving:batch_detail", args=[batch.pk]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertIn(f"فحص-{qi.pk}", detail_resp.content.decode("utf-8"))

        del_get = self.client.get(reverse("receiving:batch_delete", args=[batch.pk]))
        self.assertEqual(del_get.status_code, 200)
        self.assertIn("من سجل الاستلام ومن قسم الجودة", del_get.content.decode("utf-8"))

        del_post = self.client.post(reverse("receiving:batch_delete", args=[batch.pk]))
        self.assertEqual(del_post.status_code, 302)
        self.assertFalse(ReceivingBatch.objects.filter(pk=batch.pk).exists())
        self.assertFalse(QualityInspection.objects.filter(pk=qi.pk).exists())

    def test_activity_logs_export_requires_superuser(self):
        manager = make_manager(username="mgr_export")
        self.client.force_login(manager)
        resp_forbidden = self.client.get(reverse("core:export_xlsx", args=["activity_logs"]))
        self.assertEqual(resp_forbidden.status_code, 403)

        User = get_user_model()
        su = User.objects.create_superuser(username="su_export", password="pw", full_name="مشرف التصدير")
        self.client.force_login(su)
        resp_ok = self.client.get(reverse("core:export_xlsx", args=["activity_logs"]))
        self.assertEqual(resp_ok.status_code, 200)
        self.assertTrue(resp_ok.content.startswith(b"PK"))


class SuperuserMonitoringTests(TestCase):
    def test_monitoring_requires_superuser_and_hides_sidebar_link(self):
        manager = make_manager(username="mgr_mon")
        self.client.force_login(manager)
        resp_forbidden = self.client.get(reverse("core:superuser_monitor"))
        self.assertEqual(resp_forbidden.status_code, 403)

        dash_resp = self.client.get(reverse("core:dashboard"))
        self.assertNotIn("مراقبة النظام (Superuser)", dash_resp.content.decode("utf-8"))

        User = get_user_model()
        su = User.objects.create_superuser(username="su_mon", password="pw", full_name="مشرف المراقبة")
        self.client.force_login(su)
        resp_ok = self.client.get(reverse("core:superuser_monitor"))
        self.assertEqual(resp_ok.status_code, 200)
        html = resp_ok.content.decode("utf-8")
        self.assertIn("مراقبة النظام (Superuser)", html)
        self.assertIn("Live Users", html)

    def test_middleware_records_live_session_activity_and_errors(self):
        user = make_manager(username="mgr_track")
        self.client.force_login(user)
        mobile_ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
        resp = self.client.get(
            reverse("core:dashboard"),
            HTTP_CF_IPCOUNTRY="OM",
            HTTP_USER_AGENT=mobile_ua,
        )
        self.assertEqual(resp.status_code, 200)

        session = LiveUserSession.objects.filter(user=user).first()
        self.assertIsNotNone(session)
        self.assertEqual(session.country, "OM")
        self.assertEqual(session.device_type, "Mobile")
        self.assertEqual(session.os_name, "iOS")

        log = UserActivityLog.objects.filter(user=user, path=reverse("core:dashboard")).first()
        self.assertIsNotNone(log)
        self.assertEqual(log.action_type, "VIEW")
        self.assertEqual(log.country, "OM")

        err_resp = self.client.get(reverse("core:superuser_monitor"), HTTP_CF_IPCOUNTRY="EG")
        self.assertEqual(err_resp.status_code, 403)
        err_log = UserActivityLog.objects.filter(user=user, status_code=403).first()
        self.assertIsNotNone(err_log)
        self.assertEqual(err_log.action_type, "ERROR")
        self.assertEqual(err_log.country, "EG")


class FactoryCostsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="cost_mgr",
            full_name="مدير التكاليف",
            password="pass-cost-123",
            is_staff=True,
            is_active=True,
        )
        self.client.force_login(self.user)

    def test_factory_costs_crud_settle_and_export(self):
        from decimal import Decimal
        from core.models import FactoryCostCategory, FactoryCostEntry, FactoryCostGroup

        resp = self.client.get(reverse("core:factory_costs"))
        self.assertEqual(resp.status_code, 200)
        self.assertGreaterEqual(FactoryCostCategory.objects.count(), 5)

        cat = FactoryCostCategory.objects.filter(cost_group=FactoryCostGroup.MONTHLY).first()
        r_add = self.client.post(
            reverse("core:factory_cost_create"),
            {
                "category": cat.pk,
                "title": "فاتورة كهرباء شهر 12",
                "vendor_name": "شركة الكهرباء",
                "quantity": "1",
                "unit_cost": "450",
                "amount": "450",
                "payment_status": "CREDIT",
                "paid_amount": "200",
                "incurred_at": "2026-12-18",
            },
        )
        self.assertEqual(r_add.status_code, 302)
        entry = FactoryCostEntry.objects.get(title="فاتورة كهرباء شهر 12")
        self.assertEqual(entry.remaining_amount, Decimal("250.0000"))

        r_settle = self.client.post(
            reverse("core:factory_cost_settle", kwargs={"pk": entry.pk}),
            {"add_amount": "250"},
        )
        self.assertEqual(r_settle.status_code, 302)
        entry.refresh_from_db()
        self.assertEqual(entry.remaining_amount, Decimal("0.0000"))
        self.assertEqual(entry.payment_status, "PAID")

        r_cat = self.client.post(
            reverse("core:factory_cost_category_create"),
            {"name": "أثاث صالة الفرز", "cost_group": FactoryCostGroup.ASSETS},
        )
        self.assertEqual(r_cat.status_code, 302)
        self.assertTrue(FactoryCostCategory.objects.filter(name="أثاث صالة الفرز").exists())

        r_xlsx = self.client.get(reverse("core:export_xlsx", kwargs={"dataset": "factory_costs"}))
        self.assertEqual(r_xlsx.status_code, 200)
        self.assertIn("spreadsheetml", r_xlsx["Content-Type"])


class InvoiceDesignQRAndAttachmentTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="inv_mgr", password="secret", full_name="مدير الفواتير", is_staff=True
        )
        self.client.force_login(self.user)

    def test_qr_svg_settings_template_and_manual_invoice_attachment(self):
        from decimal import Decimal
        from django.core.files.uploadedfile import SimpleUploadedFile
        from catalog.models import Currency
        from core.models import FactoryDisplayConfig, InvoiceDesignTemplate
        from core.qr import make_qr_svg
        from parties.models import Customer, CustomerSegment, CustomerType
        from sales.models import ManualCompanyInvoice

        svg = make_qr_svg("http://127.0.0.1:8000/parties/manual-invoices/1/")
        self.assertIn("<svg", svg)
        self.assertIn('aria-label="QR Code"', svg)

        # Change invoice template in Settings
        resp = self.client.post(reverse("core:settings"), {"invoice_template": InvoiceDesignTemplate.MODERN})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(FactoryDisplayConfig.get_active_invoice_template(), InvoiceDesignTemplate.MODERN)

        cur = Currency.objects.create(code="OMR", name="ريال عماني", symbol="ر.ع", decimal_places=3, is_base_currency=True)
        cust = Customer.objects.create(
            code="W-QR-1",
            name="شركة هارس QR",
            customer_type=CustomerType.LOCAL,
            customer_segment=CustomerSegment.WASTE_BUYER,
            default_currency=cur,
            is_active=True,
        )

        img = SimpleUploadedFile("inv.jpg", b"\xff\xd8\xff\xe0test-jpeg", content_type="image/jpeg")
        cr = self.client.post(
            reverse("parties:manual_invoice_create"),
            {
                "customer": cust.pk,
                "invoice_number": "MI-QR-001",
                "currency": cur.pk,
                "description": "سمك هالك",
                "box_count": "10",
                "box_weight_kg": "55.000",
                "quantity_kg": "550.000",
                "unit_price": "0.2000",
                "payment_type": "PAID",
                "attachment": img,
            },
        )
        self.assertEqual(cr.status_code, 302)
        mi = ManualCompanyInvoice.objects.get(invoice_number="MI-QR-001")
        self.assertEqual(mi.box_count, 10)
        self.assertEqual(mi.quantity_kg, Decimal("550.000"))
        self.assertTrue(bool(mi.attachment.name))

        pr = self.client.get(reverse("parties:manual_invoice_print", args=[mi.pk]))
        self.assertEqual(pr.status_code, 200)
        self.assertContains(pr, "inv-tpl-MODERN")
        self.assertContains(pr, 'aria-label="QR Code"')
