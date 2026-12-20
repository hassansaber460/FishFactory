from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from catalog.models import StorageLocation
from catalog.tests.helpers import make_manager, make_product
from inventory.models import ProductionBatch, ProductionBatchInput, StockBalance, StockLot
from inventory.services import (
    InventoryValidationError,
    get_freezer_3d_tree,
    issue_partial_production_lots,
    post_receipt,
    post_transfer,
)
from parties.models import Supplier
from receiving.models import (
    QualityInspection,
    QualityInspectionItem,
    ReceivingBatch,
    ReceivingBatchStatus,
)


class StorageHierarchyAndCapacityTests(TestCase):
    def setUp(self):
        self.user = make_manager()
        self.product = make_product(net_weight="10.000")
        self.freezer = StorageLocation.objects.create(
            code="FRZ-CAP-1",
            name="فريزر السعة 1",
            location_type=StorageLocation.LocationType.FREEZER,
            capacity_kg=Decimal("1000.000"),
            is_active=True,
        )
        self.cold_room = StorageLocation.objects.create(
            parent=self.freezer,
            code="CLD-CAP-1",
            name="غرفة تبريد 1",
            location_type=StorageLocation.LocationType.COLD_ROOM,
            capacity_kg=Decimal("500.000"),
            is_active=True,
        )
        self.shelf = StorageLocation.objects.create(
            parent=self.cold_room,
            code="SHF-CAP-1",
            name="رف تبريد أ",
            location_type=StorageLocation.LocationType.SHELF,
            capacity_kg=Decimal("200.000"),
            is_active=True,
        )
        self.standalone_cold_room = StorageLocation.objects.create(
            parent=None,
            code="CLD-ROOT-1",
            name="غرفة تبريد مستقلة",
            location_type=StorageLocation.LocationType.COLD_ROOM,
            capacity_kg=Decimal("300.000"),
            is_active=True,
        )
        self.batch = ProductionBatch.objects.create(
            batch_code="PB-CAP-01",
            freezing_location=self.freezer,
            started_at=timezone.now(),
            status="IN_PROGRESS",
            created_by=self.user,
        )
        self.lot = StockLot.objects.create(
            lot_code="LOT-CAP-01",
            production_batch=self.batch,
            product=self.product,
            quantity_produced=Decimal("250.000"),
            box_count=25,
            produced_at=timezone.now(),
            status="AVAILABLE",
            created_by=self.user,
        )

    def test_cold_rooms_and_shelves_appear_and_near_full_warnings_work(self):
        post_receipt(
            stock_lot=self.lot,
            to_location=self.freezer,
            quantity=Decimal("250.000"),
            performed_by=self.user,
        )
        # Store 170 kg onto shelf (170 / 200 = 85% -> near full warning!)
        post_transfer(
            stock_lot=self.lot,
            from_location=self.freezer,
            to_location=self.shelf,
            quantity=Decimal("170.000"),
            performed_by=self.user,
        )

        tree = get_freezer_3d_tree()
        root_codes = {n["code"]: n for n in tree["freezers"]}
        self.assertIn("FRZ-CAP-1", root_codes)
        self.assertIn("CLD-ROOT-1", root_codes)

        frz_node = root_codes["FRZ-CAP-1"]
        self.assertEqual(frz_node["percent"], 25)
        self.assertEqual(frz_node["remaining_kg"], "750.000")

        cld_node = frz_node["children"][0]
        self.assertEqual(cld_node["code"], "CLD-CAP-1")
        self.assertEqual(cld_node["percent"], 34)
        self.assertEqual(cld_node["remaining_kg"], "330.000")

        shf_node = cld_node["children"][0]
        self.assertEqual(shf_node["code"], "SHF-CAP-1")
        self.assertEqual(shf_node["percent"], 85)
        self.assertEqual(shf_node["remaining_kg"], "30.000")
        self.assertEqual(shf_node["state"], "near")
        self.assertTrue(tree["has_capacity_warning"])
        warn_codes = {w["code"] for w in tree["near_or_full"]}
        self.assertIn("SHF-CAP-1", warn_codes)

        bal = StockBalance.objects.get(stock_lot=self.lot, storage_location=self.shelf)
        self.assertEqual(bal.quantity_on_hand, Decimal("170.000"))

    def test_cannot_receive_or_transfer_exceeding_capacity(self):
        # Attempting to receive 1050 kg into 1000 kg freezer must fail.
        with self.assertRaises(InventoryValidationError) as ctx:
            post_receipt(
                stock_lot=self.lot,
                to_location=self.freezer,
                quantity=Decimal("1050.000"),
                performed_by=self.user,
            )
        self.assertIn("تتجاوز السعة المتاحة", str(ctx.exception))

        # Receive 250 kg within capacity, then fail transferring 220 kg onto 200 kg shelf.
        post_receipt(
            stock_lot=self.lot,
            to_location=self.freezer,
            quantity=Decimal("250.000"),
            performed_by=self.user,
        )
        with self.assertRaises(InventoryValidationError) as ctx2:
            post_transfer(
                stock_lot=self.lot,
                from_location=self.freezer,
                to_location=self.shelf,
                quantity=Decimal("220.000"),
                performed_by=self.user,
            )
        self.assertIn("SHF-CAP-1", str(ctx2.exception))

    def test_issue_production_lot_to_chosen_storage_location_and_capacity_limit(self):
        from parties.models import SupplierSourceType

        sup = Supplier.objects.create(
            code="SUP-CAP",
            name="مورد سعة",
            source_type=SupplierSourceType.SUPPLIER,
            is_active=True,
        )
        rb = ReceivingBatch.objects.create(
            batch_code="RB-CAP-1",
            supplier=sup,
            received_at=timezone.now(),
            status=ReceivingBatchStatus.COMPLETED,
            created_by=self.user,
        )
        qi = QualityInspection.objects.create(
            receiving_batch=rb,
            inspected_by=self.user,
            inspection_date=timezone.now(),
            created_by=self.user,
        )
        qii = QualityInspectionItem.objects.create(
            quality_inspection=qi,
            fish_species=self.product.fish_size.fish_species,
            received_quantity=Decimal("300.000"),
            accepted_quantity=Decimal("300.000"),
            rejected_quantity=Decimal("0.000"),
            waste_quantity=Decimal("0.000"),
            created_by=self.user,
        )
        batch2 = ProductionBatch.objects.create(
            batch_code="PB-CAP-02",
            freezing_location=self.freezer,
            started_at=timezone.now(),
            status="IN_PROGRESS",
            created_by=self.user,
        )
        ProductionBatchInput.objects.create(
            production_batch=batch2,
            quality_inspection_item=qii,
            quantity_used=Decimal("300.000"),
            created_by=self.user,
        )
        now = timezone.now()
        # Exceeding chosen shelf capacity (250 > 200) must fail atomically
        with self.assertRaises(InventoryValidationError) as ctx:
            issue_partial_production_lots(
                batch2,
                lot_specs=[
                    {
                        "lot_code": "LOT-OVER-SHELF",
                        "product": self.product,
                        "storage_location": self.shelf,
                        "total_quantity": Decimal("250.000"),
                        "freezing_started_at": now,
                        "freezing_ended_at": now + timedelta(hours=8),
                    }
                ],
                performed_by=self.user,
            )
        self.assertIn("SHF-CAP-1", str(ctx.exception))
        self.assertFalse(StockLot.objects.filter(lot_code="LOT-OVER-SHELF").exists())

        # Within shelf capacity (150 <= 200) stores directly onto chosen shelf!
        _, created = issue_partial_production_lots(
            batch2,
            lot_specs=[
                {
                    "lot_code": "LOT-ON-SHELF",
                    "product": self.product,
                    "storage_location": self.shelf,
                    "total_quantity": Decimal("150.000"),
                    "freezing_started_at": now,
                    "freezing_ended_at": now + timedelta(hours=8),
                }
            ],
            performed_by=self.user,
        )
        self.assertEqual(len(created), 1)
        bal = StockBalance.objects.get(stock_lot=created[0], storage_location=self.shelf)
        self.assertEqual(bal.quantity_on_hand, Decimal("150.000"))

    def test_issue_two_lots_api_returns_both_in_batch_and_freezer_tree(self):
        from parties.models import SupplierSourceType
        from django.urls import reverse

        supplier = Supplier.objects.create(
            code="SUP-2L",
            name="مورد بالتتين",
            source_type=SupplierSourceType.SUPPLIER,
            is_active=True,
        )
        rb = ReceivingBatch.objects.create(
            batch_code="RB-2L-01",
            supplier=supplier,
            received_at=timezone.now(),
            status=ReceivingBatchStatus.COMPLETED,
            completed_at=timezone.now(),
            completed_by=self.user,
            created_by=self.user,
        )
        qi = QualityInspection.objects.create(
            receiving_batch=rb,
            inspected_by=self.user,
            inspection_date=timezone.now(),
            created_by=self.user,
        )
        qii = QualityInspectionItem.objects.create(
            quality_inspection=qi,
            fish_species=self.product.fish_size.fish_species,
            received_quantity=Decimal("200.000"),
            accepted_quantity=Decimal("200.000"),
            rejected_quantity=Decimal("0.000"),
            waste_quantity=Decimal("0.000"),
            created_by=self.user,
        )
        start_dt = timezone.localtime(timezone.now())
        start_str = start_dt.strftime("%Y-%m-%dT%H:%M")
        exp_str = (start_dt + timedelta(hours=8)).strftime("%Y-%m-%dT%H:%M")
        batch = ProductionBatch.objects.create(
            batch_code="PB-2L-01",
            freezing_location=self.freezer,
            started_at=start_dt,
            expected_freezing_ended_at=start_dt + timedelta(hours=8),
            status="IN_PROGRESS",
            created_by=self.user,
        )
        ProductionBatchInput.objects.create(
            production_batch=batch,
            quality_inspection_item=qii,
            quantity_used=Decimal("200.000"),
            created_by=self.user,
        )

        self.client.force_login(self.user)
        resp = self.client.post(
            reverse("inventory:cold_storage_3d_production_issue_lots", args=[batch.pk]),
            data={
                "lots-TOTAL_FORMS": "2",
                "lots-INITIAL_FORMS": "0",
                "lots-MIN_NUM_FORMS": "1",
                "lots-MAX_NUM_FORMS": "1000",
                "lots-0-product": str(self.product.pk),
                "lots-0-storage_location": str(self.cold_room.pk),
                "lots-0-total_quantity": "80.000",
                "lots-0-lot_code": "TWO-LOT-1",
                "lots-0-freezing_started_at": start_str,
                "lots-0-expected_freezing_ended_at": exp_str,
                "lots-0-freezing_ended_at": exp_str,
                "lots-0-status": "AVAILABLE",
                "lots-1-product": str(self.product.pk),
                "lots-1-storage_location": str(self.shelf.pk),
                "lots-1-total_quantity": "70.000",
                "lots-1-lot_code": "TWO-LOT-2",
                "lots-1-freezing_started_at": start_str,
                "lots-1-expected_freezing_ended_at": exp_str,
                "lots-1-freezing_ended_at": exp_str,
                "lots-1-status": "AVAILABLE",
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content.decode())
        payload = resp.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["lot_codes"], ["TWO-LOT-1", "TWO-LOT-2"])
        pb_row = next(p for p in payload["state"]["production_batches"] if p["id"] == batch.pk)
        self.assertEqual([l["lot_code"] for l in pb_row["issued_lots"]], ["TWO-LOT-1", "TWO-LOT-2"])

        freezer_node = next(f for f in payload["state"]["freezer_tree"]["freezers"] if f["id"] == self.freezer.pk)
        room_node = next(c for c in freezer_node["children"] if c["id"] == self.cold_room.pk)
        shelf_node = next(c for c in room_node["children"] if c["id"] == self.shelf.pk)
        self.assertIn("TWO-LOT-1", [l["lot_code"] for l in room_node["direct_lots"]])
        self.assertIn("TWO-LOT-2", [l["lot_code"] for l in shelf_node["direct_lots"]])

    def test_cold_storage_3d_api_errors_use_arabic_field_labels(self):
        from django.urls import reverse

        self.client.force_login(self.user)
        resp = self.client.post(reverse("inventory:cold_storage_3d_transfer"), data={})
        self.assertEqual(resp.status_code, 400)
        errors = resp.json()["errors"]
        self.assertNotIn("stock_lot", errors)
        self.assertNotIn("from_location", errors)
        self.assertIn("بالتة المخزون", errors)
        self.assertIn("من موقع", errors)

    def test_quick_create_invoice_from_selected_freezer_lots(self):
        import json
        from django.urls import reverse
        from catalog.models import Currency
        from parties.models import Customer, CustomerType
        from sales.models import SalesInvoice

        from inventory.models import StockLotStatus

        prod2 = make_product(code="PRD-CAP-2", net_weight="10.000")
        now = timezone.now()
        lot1 = StockLot.objects.create(
            lot_code="QCART-L1",
            production_batch=self.batch,
            product=self.product,
            quantity_produced=Decimal("100.000"),
            box_count=10,
            freezing_started_at=now - timedelta(hours=8),
            expected_freezing_ended_at=now,
            freezing_ended_at=now,
            produced_at=now,
            status=StockLotStatus.AVAILABLE,
            created_by=self.user,
        )
        lot2 = StockLot.objects.create(
            lot_code="QCART-L2",
            production_batch=self.batch,
            product=prod2,
            quantity_produced=Decimal("60.000"),
            box_count=6,
            freezing_started_at=now - timedelta(hours=8),
            expected_freezing_ended_at=now,
            freezing_ended_at=now,
            produced_at=now,
            status=StockLotStatus.AVAILABLE,
            created_by=self.user,
        )
        post_receipt(stock_lot=lot1, to_location=self.cold_room, quantity=Decimal("100.000"), performed_by=self.user)
        post_receipt(stock_lot=lot2, to_location=self.shelf, quantity=Decimal("60.000"), performed_by=self.user)

        currency = Currency.objects.create(code="OMR", name="ريال عماني", symbol="ر.ع", is_base_currency=True, decimal_places=3)
        customer = Customer.objects.create(
            code="CUST-QC",
            name="عميل السلة التلقائية",
            customer_type=CustomerType.LOCAL,
            default_currency=currency,
            is_active=True,
        )

        self.client.force_login(self.user)
        resp = self.client.post(
            reverse("inventory:cold_storage_3d_sales_invoice_quick_create"),
            data={
                "invoice_number": "INV-QC-001",
                "customer": str(customer.pk),
                "sale_type": "LOCAL",
                "currency": str(currency.pk),
                "invoice_date": timezone.localtime(now).strftime("%Y-%m-%dT%H:%M"),
                "payment_type": "CREDIT",
                "items_json": json.dumps([
                    {
                        "product_id": self.product.pk,
                        "stock_lot_id": lot1.pk,
                        "storage_location_id": self.cold_room.pk,
                        "quantity": "40",
                        "unit_price": "2.5",
                        "discount_amount": "0",
                    },
                    {
                        "product_id": prod2.pk,
                        "stock_lot_id": lot2.pk,
                        "storage_location_id": self.shelf.pk,
                        "quantity": "30",
                        "unit_price": "3",
                        "discount_amount": "0",
                    },
                ]),
            },
        )
        self.assertEqual(resp.status_code, 200, resp.content.decode())
        payload = resp.json()
        self.assertTrue(payload["ok"])
        inv = SalesInvoice.objects.get(pk=payload["invoice_id"])
        self.assertEqual(inv.items.count(), 2)
        self.assertEqual(inv.total_amount, Decimal("190.000"))
