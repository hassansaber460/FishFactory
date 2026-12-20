from decimal import Decimal, InvalidOperation

from django.db import IntegrityError
from django.db.models import F, Sum
from django.urls import reverse
from django.utils import timezone

from catalog.models import StorageLocation
from core.db import run_in_immediate_tx
from inventory.models import (
    MovementType,
    ProductionBatch,
    ProductionBatchStatus,
    StockBalance,
    StockLot,
    StockLotStatus,
    StockMovement,
)
from inventory.services.exceptions import InventoryValidationError
from sales.models import InvoiceStatus, SalesInvoiceItem

BALANCE_LOCATION_TYPES = {
    StorageLocation.LocationType.FREEZER,
    StorageLocation.LocationType.COLD_ROOM,
    StorageLocation.LocationType.ROW,
    StorageLocation.LocationType.RACK,
    StorageLocation.LocationType.SHELF,
    StorageLocation.LocationType.PALLET,
    StorageLocation.LocationType.POSITION,
}

REFRIGERATOR_LOCATION_TYPES = {
    StorageLocation.LocationType.FREEZER,
    StorageLocation.LocationType.COLD_ROOM,
}

NEAR_CAPACITY_THRESHOLD_PCT = 80
FULL_CAPACITY_THRESHOLD_PCT = 95


def get_location_root_refrigerator(location: StorageLocation | None) -> StorageLocation | None:
    """Walk up the StorageLocation parent hierarchy to its root FREEZER / COLD_ROOM."""
    if location is None:
        return None
    visited = set()
    curr = location
    while curr is not None and curr.pk not in visited:
        if curr.location_type in REFRIGERATOR_LOCATION_TYPES:
            return curr
        visited.add(curr.pk)
        curr = curr.parent
    return location


def get_location_path_label(location: StorageLocation | None) -> str:
    """Return readable RTL hierarchy path e.g. 'CLD-01 ← صف 1 ← رف ب'."""
    if location is None:
        return "—"
    parts = []
    visited = set()
    curr = location
    while curr is not None and curr.pk not in visited:
        parts.append(f"{curr.code} - {curr.name}")
        visited.add(curr.pk)
        curr = curr.parent
    parts.reverse()
    return " ← ".join(parts)


def get_refrigerator_visual_states() -> dict:
    """
    Build real-inventory occupancy, internal partition hierarchy, stored lots, active freezing
    batches, and visual states for every active FREEZER and COLD_ROOM.
    Aggregates physical StockBalances at the unit itself plus descendant POSITION locations
    (never double counting).
    """
    now = timezone.localtime()
    all_locations = {
        loc.pk: loc
        for loc in StorageLocation.objects.select_related("parent").all()
    }
    root_map: dict[int, int] = {}
    children_by_parent: dict[int, list[StorageLocation]] = {}
    for pk, loc in all_locations.items():
        if loc.parent_id:
            children_by_parent.setdefault(loc.parent_id, []).append(loc)
        curr = loc
        seen = set()
        root_pk = pk
        while curr is not None and curr.pk not in seen:
            seen.add(curr.pk)
            if curr.location_type in REFRIGERATOR_LOCATION_TYPES:
                root_pk = curr.pk
                break
            curr = all_locations.get(curr.parent_id) if curr.parent_id else None
        root_map[pk] = root_pk

    def _collect_descendants(root_id: int) -> list[StorageLocation]:
        result = []
        queue = list(sorted(children_by_parent.get(root_id, []), key=lambda x: x.code))
        seen_ids = set()
        while queue:
            node = queue.pop(0)
            if node.pk in seen_ids:
                continue
            seen_ids.add(node.pk)
            if node.is_active and node.location_type not in REFRIGERATOR_LOCATION_TYPES:
                result.append(node)
            for child in sorted(children_by_parent.get(node.pk, []), key=lambda x: x.code):
                queue.append(child)
        return result

    used_by_root: dict[int, Decimal] = {}
    used_by_loc: dict[int, Decimal] = {}
    balances_by_loc: dict[int, list[dict]] = {}
    lots_by_root: dict[int, list[dict]] = {}

    for bal in (
        StockBalance.objects.filter(quantity_on_hand__gt=0)
        .select_related(
            "storage_location",
            "stock_lot__product__fish_size__fish_species",
            "stock_lot__product__fish_size__size",
            "stock_lot__product__fish_grade",
        )
        .order_by("-quantity_on_hand", "stock_lot__lot_code")
    ):
        qty = (bal.quantity_on_hand or Decimal("0.000")).quantize(Decimal("0.001"))
        loc_pk = bal.storage_location_id
        r_pk = root_map.get(loc_pk, loc_pk)
        used_by_root[r_pk] = (used_by_root.get(r_pk, Decimal("0.000")) + qty).quantize(Decimal("0.001"))
        used_by_loc[loc_pk] = (used_by_loc.get(loc_pk, Decimal("0.000")) + qty).quantize(Decimal("0.001"))

        prod = bal.stock_lot.product
        lot_info = {
            "lot_id": bal.stock_lot_id,
            "lot_code": bal.stock_lot.lot_code,
            "lot_status": bal.stock_lot.status,
            "lot_status_label": bal.stock_lot.get_status_display(),
            "product_code": prod.code,
            "species_name": prod.fish_size.fish_species.name_ar,
            "size_name": prod.fish_size.size.name_ar,
            "grade_name": prod.fish_grade.name_ar,
            "location_code": bal.storage_location.code,
            "location_name": bal.storage_location.name,
            "quantity_kg": qty,
            "box_count": bal.stock_lot.box_count,
            "notes": bal.stock_lot.notes or "",
        }
        balances_by_loc.setdefault(loc_pk, []).append(lot_info)
        lots_by_root.setdefault(r_pk, []).append(lot_info)

    active_batches_by_loc: dict[int, list[dict]] = {}
    for batch in (
        ProductionBatch.objects.filter(status=ProductionBatchStatus.IN_PROGRESS)
        .order_by("started_at")
    ):
        exp_local = (
            timezone.localtime(batch.expected_freezing_ended_at)
            if batch.expected_freezing_ended_at
            else None
        )
        start_local = timezone.localtime(batch.started_at)
        active_batches_by_loc.setdefault(batch.freezing_location_id, []).append(
            {
                "id": batch.pk,
                "batch_code": batch.batch_code,
                "started_at": start_local,
                "expected_end": exp_local,
                "expected_end_iso": exp_local.isoformat() if exp_local else "",
            }
        )

    def _compute_state(used: Decimal, cap: Decimal | None):
        rem = (
            max(cap - used, Decimal("0.000")).quantize(Decimal("0.001"))
            if cap is not None
            else None
        )
        pct = (
            min(int((used / cap) * 100), 100)
            if cap is not None and cap > Decimal("0.000")
            else (100 if cap == Decimal("0.000") and used > 0 else None)
        )
        if pct is not None and pct >= FULL_CAPACITY_THRESHOLD_PCT:
            return rem, pct, "full", "ممتلئة"
        if pct is not None and pct >= NEAR_CAPACITY_THRESHOLD_PCT:
            return rem, pct, "near", "قرب الامتلاء"
        return rem, pct, "normal", "طبيعي"

    units = []
    near_or_full = []
    total_used_all = Decimal("0.000")
    total_cap_all = Decimal("0.000")
    has_any_cap = False

    for loc in (
        StorageLocation.objects.filter(
            location_type__in=REFRIGERATOR_LOCATION_TYPES,
            is_active=True,
        ).order_by("location_type", "code")
    ):
        used_kg = used_by_root.get(loc.pk, Decimal("0.000")).quantize(Decimal("0.001"))
        cap = loc.capacity_kg.quantize(Decimal("0.001")) if loc.capacity_kg is not None else None
        remaining_kg, pct, state, state_label = _compute_state(used_kg, cap)

        total_used_all = (total_used_all + used_kg).quantize(Decimal("0.001"))
        if cap is not None:
            total_cap_all = (total_cap_all + cap).quantize(Decimal("0.001"))
            has_any_cap = True

        # Build internal divisions (configured sub-locations + direct fridge bays)
        divisions = []
        descendants = _collect_descendants(loc.pk)
        for sub in descendants:
            if sub.location_type in (
                StorageLocation.LocationType.POSITION,
                StorageLocation.LocationType.PALLET,
                StorageLocation.LocationType.SHELF,
                StorageLocation.LocationType.RACK,
                StorageLocation.LocationType.ROW,
            ):
                # Aggregate balances on this sub-location itself (for POSITION) or its direct children
                sub_used = used_by_loc.get(sub.pk, Decimal("0.000")).quantize(Decimal("0.001"))
                sub_lots = list(balances_by_loc.get(sub.pk, []))
                if sub.location_type != StorageLocation.LocationType.POSITION:
                    # Include descendant POSITION balances under this rack/row/shelf for visibility
                    for desc_sub in _collect_descendants(sub.pk):
                        sub_used = (sub_used + used_by_loc.get(desc_sub.pk, Decimal("0.000"))).quantize(Decimal("0.001"))
                        sub_lots.extend(balances_by_loc.get(desc_sub.pk, []))
                sub_cap = sub.capacity_kg.quantize(Decimal("0.001")) if sub.capacity_kg is not None else None
                sub_rem, sub_pct, sub_state, sub_state_label = _compute_state(sub_used, sub_cap)
                divisions.append(
                    {
                        "id": sub.pk,
                        "code": sub.code,
                        "name": sub.name,
                        "type_code": sub.location_type,
                        "type_label": sub.get_location_type_display(),
                        "used_kg": sub_used,
                        "capacity_kg": sub_cap,
                        "remaining_kg": sub_rem,
                        "percent": sub_pct,
                        "state": sub_state,
                        "state_label": sub_state_label,
                        "lots": sub_lots[:4],
                        "lots_count": len(sub_lots),
                    }
                )

        direct_used = used_by_loc.get(loc.pk, Decimal("0.000")).quantize(Decimal("0.001"))
        direct_lots = balances_by_loc.get(loc.pk, [])
        if direct_used > 0 or not divisions:
            divisions.insert(
                0,
                {
                    "id": loc.pk,
                    "code": loc.code,
                    "name": "أرضية الثلاجة الرئيسية" if divisions else "ساحة التخزين المباشر",
                    "type_code": loc.location_type,
                    "type_label": loc.get_location_type_display(),
                    "used_kg": direct_used,
                    "capacity_kg": cap if not divisions else None,
                    "remaining_kg": remaining_kg if not divisions else None,
                    "percent": pct if not divisions else None,
                    "state": state,
                    "state_label": state_label,
                    "lots": direct_lots[:4],
                    "lots_count": len(direct_lots),
                },
            )

        unit_lots = lots_by_root.get(loc.pk, [])
        entry = {
            "location": loc,
            "used_kg": used_kg,
            "capacity_kg": cap,
            "remaining_kg": remaining_kg,
            "percent": pct,
            "state": state,
            "state_label": state_label,
            "divisions": divisions,
            "divisions_count": len(divisions),
            "lots": unit_lots,
            "lots_count": len(unit_lots),
            "active_batches": active_batches_by_loc.get(loc.pk, []),
        }
        units.append(entry)
        if state in ("near", "full"):
            near_or_full.append(entry)

    return {
        "units": units,
        "near_or_full": near_or_full,
        "has_capacity_warning": bool(near_or_full),
        "warning_message": "الثلاجات تقترب من السعة الكاملة." if near_or_full else "",
        "total_used_kg": total_used_all,
        "total_capacity_kg": total_cap_all if has_any_cap else None,
        "server_now_iso": now.isoformat(),
        "server_time_str": now.strftime("%H:%M:%S"),
        "server_date_str": now.strftime("%Y-%m-%d"),
    }


def get_freezer_3d_tree() -> dict:
    """
    Build a JSON-serializable hierarchical tree starting ONLY from active FREEZER root
    locations (excluding WAREHOUSE) with nested sub-divisions, direct/aggregate stock
    balances, lots, box notes, active freezing batches, and capacity states.
    """
    now = timezone.localtime()
    all_locations = {
        loc.pk: loc
        for loc in StorageLocation.objects.filter(is_active=True)
        .select_related("parent")
        .order_by("code")
    }
    children_map: dict[int, list[StorageLocation]] = {}
    for loc in all_locations.values():
        if loc.parent_id and loc.parent_id in all_locations:
            children_map.setdefault(loc.parent_id, []).append(loc)

    from sales.models import InvoiceStatus, SalesInvoiceItem
    from sales.services.sales_service import (
        get_invoice_item_dispatch_stats,
        get_invoice_net_dispatched,
    )

    lot_loc_reserved: dict[tuple[int, int | None], Decimal] = {}
    lot_loc_invoices: dict[tuple[int, int | None], list[dict]] = {}
    product_unalloc_reserved: dict[int, Decimal] = {}
    product_unalloc_invoices: dict[int, list[dict]] = {}
    invoice_can_cancel_cache: dict[int, bool] = {}

    for res_item in (
        SalesInvoiceItem.objects.filter(sales_invoice__status=InvoiceStatus.APPROVED)
        .select_related("sales_invoice__customer")
        .order_by("sales_invoice_id", "pk")
    ):
        rem = get_invoice_item_dispatch_stats(res_item)["remaining"]
        if rem <= Decimal("0.000"):
            continue
        inv_id = res_item.sales_invoice_id
        if inv_id not in invoice_can_cancel_cache:
            invoice_can_cancel_cache[inv_id] = (
                get_invoice_net_dispatched(res_item.sales_invoice) == Decimal("0.000")
            )
        inv_info = {
            "invoice_id": inv_id,
            "invoice_number": res_item.sales_invoice.invoice_number,
            "customer_id": res_item.sales_invoice.customer_id,
            "customer_name": res_item.sales_invoice.customer.name,
            "notes": res_item.sales_invoice.notes or "",
            "remaining_kg": str(rem),
            "can_cancel": invoice_can_cancel_cache[inv_id],
        }
        if res_item.stock_lot_id:
            rkey = (res_item.stock_lot_id, res_item.storage_location_id)
            lot_loc_reserved[rkey] = (
                lot_loc_reserved.get(rkey, Decimal("0.000")) + rem
            ).quantize(Decimal("0.001"))
            lot_loc_invoices.setdefault(rkey, []).append({**inv_info, "is_lot_specific": True})
        else:
            pid = res_item.product_id
            product_unalloc_reserved[pid] = (
                product_unalloc_reserved.get(pid, Decimal("0.000")) + rem
            ).quantize(Decimal("0.001"))
            product_unalloc_invoices.setdefault(pid, []).append({**inv_info, "is_lot_specific": False})

    balances_by_loc: dict[int, list[dict]] = {}
    direct_used_by_loc: dict[int, Decimal] = {}
    direct_reserved_by_loc: dict[int, Decimal] = {}
    for bal in (
        StockBalance.objects.filter(quantity_on_hand__gt=0)
        .select_related(
            "storage_location",
            "stock_lot__production_batch",
            "stock_lot__product__fish_size__fish_species",
            "stock_lot__product__fish_size__size",
            "stock_lot__product__fish_size__unit_of_measure",
            "stock_lot__product__fish_grade",
        )
        .prefetch_related(
            "stock_lot__boxes",
            "stock_lot__production_batch__inputs__quality_inspection_item__quality_inspection__receiving_batch__supplier",
        )
        .order_by("-quantity_on_hand", "stock_lot__lot_code")
    ):
        loc_pk = bal.storage_location_id
        qty = (bal.quantity_on_hand or Decimal("0.000")).quantize(Decimal("0.001"))
        direct_used_by_loc[loc_pk] = (
            direct_used_by_loc.get(loc_pk, Decimal("0.000")) + qty
        ).quantize(Decimal("0.001"))

        lot = bal.stock_lot
        prod = lot.product
        root_fridge = get_location_root_refrigerator(bal.storage_location)
        direct_res = Decimal("0.000")
        res_invoices: list[dict] = []
        if lot.status == StockLotStatus.AVAILABLE:
            direct_res = (
                lot_loc_reserved.get((lot.pk, loc_pk), Decimal("0.000"))
                + lot_loc_reserved.get((lot.pk, None), Decimal("0.000"))
            )
            res_invoices.extend(lot_loc_invoices.get((lot.pk, loc_pk), []))
            res_invoices.extend(lot_loc_invoices.get((lot.pk, None), []))
            if root_fridge and root_fridge.pk != loc_pk:
                direct_res += lot_loc_reserved.get((lot.pk, root_fridge.pk), Decimal("0.000"))
                res_invoices.extend(lot_loc_invoices.get((lot.pk, root_fridge.pk), []))
            direct_res = direct_res.quantize(Decimal("0.001"))

        reserved_effective = min(direct_res, qty).quantize(Decimal("0.001"))
        if reserved_effective > Decimal("0.000"):
            direct_reserved_by_loc[loc_pk] = (
                direct_reserved_by_loc.get(loc_pk, Decimal("0.000")) + reserved_effective
            ).quantize(Decimal("0.001"))

        net_available = (
            max(qty - direct_res, Decimal("0.000")).quantize(Decimal("0.001"))
            if lot.status == StockLotStatus.AVAILABLE
            else Decimal("0.000")
        )
        unalloc_prod_res = (
            product_unalloc_reserved.get(prod.pk, Decimal("0.000")).quantize(Decimal("0.001"))
            if lot.status == StockLotStatus.AVAILABLE
            else Decimal("0.000")
        )
        all_res_invoices = res_invoices + (
            product_unalloc_invoices.get(prod.pk, []) if unalloc_prod_res > Decimal("0.000") else []
        )
        boxes_list = list(lot.boxes.all())
        separate_boxes = [
            {
                "box_number": b.box_number,
                "weight_kg": str(b.weight_kg),
                "notes": b.notes or "",
            }
            for b in boxes_list
            if b.is_separate
        ]
        standard_boxes_count = sum(1 for b in boxes_list if not b.is_separate) if boxes_list else lot.box_count

        suppliers = []
        seen_sup_keys = set()
        for inp in lot.production_batch.inputs.all():
            rb = inp.quality_inspection_item.quality_inspection.receiving_batch
            key = (rb.supplier_id, rb.batch_code)
            if key not in seen_sup_keys:
                seen_sup_keys.add(key)
                suppliers.append(
                    {
                        "supplier_name": rb.supplier.name,
                        "receiving_code": rb.batch_code,
                    }
                )

        balances_by_loc.setdefault(loc_pk, []).append(
            {
                "balance_id": bal.pk,
                "lot_id": lot.pk,
                "lot_code": lot.lot_code,
                "batch_id": lot.production_batch_id,
                "batch_code": lot.production_batch.batch_code,
                "batch_url": reverse("inventory:batch_detail", kwargs={"pk": lot.production_batch_id}),
                "product_id": prod.pk,
                "product_code": prod.code,
                "product_url": reverse("catalog:product_detail", kwargs={"pk": prod.pk}),
                "species_name": prod.fish_size.fish_species.name_ar,
                "size_name": prod.fish_size.size.name_ar,
                "grade_name": prod.fish_grade.name_ar,
                "unit_symbol": prod.fish_size.unit_of_measure.symbol,
                "net_weight_per_box": str(prod.net_weight_per_box),
                "min_box_weight": str(prod.min_box_weight) if prod.min_box_weight is not None else None,
                "max_box_weight": str(prod.max_box_weight) if prod.max_box_weight is not None else None,
                "location_code": bal.storage_location.code,
                "location_name": bal.storage_location.name,
                "location_path": get_location_path_label(bal.storage_location),
                "quantity_kg": str(qty),
                "quantity_num": float(qty),
                "reserved_kg": str(direct_res),
                "reserved_num": float(direct_res),
                "reserved_effective_kg": str(reserved_effective),
                "unallocated_product_reserved_kg": str(unalloc_prod_res),
                "net_available_kg": str(net_available),
                "net_available_num": float(net_available),
                "is_reserved": direct_res > Decimal("0.000"),
                "reserving_invoices": all_res_invoices,
                "quantity_produced": str(lot.quantity_produced),
                "box_count": lot.box_count,
                "standard_boxes_count": standard_boxes_count,
                "separate_boxes": separate_boxes,
                "status": lot.status,
                "status_label": lot.get_status_display(),
                "expiry_date": lot.expiry_date.strftime("%Y-%m-%d") if lot.expiry_date else "—",
                "produced_at": timezone.localtime(lot.produced_at).strftime("%Y-%m-%d %H:%M") if lot.produced_at else "—",
                "freezing_started_at": (
                    timezone.localtime(lot.freezing_started_at).strftime("%Y-%m-%d %H:%M")
                    if lot.freezing_started_at
                    else "—"
                ),
                "expected_freezing_ended_at": (
                    timezone.localtime(lot.expected_freezing_ended_at).strftime("%Y-%m-%d %H:%M")
                    if lot.expected_freezing_ended_at
                    else "—"
                ),
                "freezing_ended_at": (
                    timezone.localtime(lot.freezing_ended_at).strftime("%Y-%m-%d %H:%M")
                    if lot.freezing_ended_at
                    else "—"
                ),
                "notes": lot.notes or "",
                "has_separate_box": bool(separate_boxes),
                "suppliers": suppliers,
                "lot_url": reverse("inventory:lot_detail", kwargs={"pk": lot.pk}),
                "transfer_url": f"{reverse('inventory:transfer_create')}?stock_lot={lot.pk}&from_location={loc_pk}",
            }
        )

    active_batches_by_loc: dict[int, list[dict]] = {}
    for batch in (
        ProductionBatch.objects.filter(status=ProductionBatchStatus.IN_PROGRESS)
        .order_by("started_at")
    ):
        start_local = timezone.localtime(batch.started_at)
        exp_local = (
            timezone.localtime(batch.expected_freezing_ended_at)
            if batch.expected_freezing_ended_at
            else None
        )
        active_batches_by_loc.setdefault(batch.freezing_location_id, []).append(
            {
                "id": batch.pk,
                "batch_code": batch.batch_code,
                "started_at": start_local.strftime("%Y-%m-%d %H:%M"),
                "expected_end": exp_local.strftime("%Y-%m-%d %H:%M") if exp_local else "—",
                "expected_end_iso": exp_local.isoformat() if exp_local else "",
                "detail_url": reverse("inventory:batch_detail", kwargs={"pk": batch.pk}),
            }
        )

    type_labels = dict(StorageLocation.LocationType.choices)

    def _allowed_children_for(loc_type: str) -> list[dict]:
        allowed = []
        for child_type, parents in StorageLocation.ALLOWED_PARENT_TYPES.items():
            if loc_type in parents:
                allowed.append({"code": child_type, "label": type_labels.get(child_type, child_type)})
        return allowed

    def _compute_state(used: Decimal, cap: Decimal | None):
        rem = (
            max(cap - used, Decimal("0.000")).quantize(Decimal("0.001"))
            if cap is not None
            else None
        )
        pct = (
            min(int((used / cap) * 100), 100)
            if cap is not None and cap > Decimal("0.000")
            else (100 if cap == Decimal("0.000") and used > 0 else None)
        )
        if pct is not None and pct >= FULL_CAPACITY_THRESHOLD_PCT:
            return rem, pct, "full", "ممتلئة"
        if pct is not None and pct >= NEAR_CAPACITY_THRESHOLD_PCT:
            return rem, pct, "near", "قرب الامتلاء"
        return rem, pct, "normal", "طبيعي"

    def _build_node(loc: StorageLocation, seen_ids: set[int]) -> dict:
        seen_ids = seen_ids | {loc.pk}
        direct_used = direct_used_by_loc.get(loc.pk, Decimal("0.000")).quantize(Decimal("0.001"))
        direct_reserved = direct_reserved_by_loc.get(loc.pk, Decimal("0.000")).quantize(Decimal("0.001"))
        direct_lots = balances_by_loc.get(loc.pk, [])

        child_nodes = []
        total_used = direct_used
        total_reserved = direct_reserved
        total_lots_count = len(direct_lots)
        reserved_lots_count = sum(1 for item in direct_lots if item["is_reserved"])
        for child_loc in sorted(children_map.get(loc.pk, []), key=lambda x: x.code):
            if child_loc.pk in seen_ids:
                continue
            child_dict = _build_node(child_loc, seen_ids)
            child_nodes.append(child_dict)
            total_used = (total_used + Decimal(child_dict["total_used_kg"])).quantize(Decimal("0.001"))
            total_reserved = (total_reserved + Decimal(child_dict["total_reserved_kg"])).quantize(Decimal("0.001"))
            total_lots_count += child_dict["total_lots_count"]
            reserved_lots_count += child_dict.get("reserved_lots_count", 0)

        cap = loc.capacity_kg.quantize(Decimal("0.001")) if loc.capacity_kg is not None else None
        rem, pct, state, state_label = _compute_state(total_used, cap)
        total_free = max(total_used - total_reserved, Decimal("0.000")).quantize(Decimal("0.001"))
        return {
            "id": loc.pk,
            "code": loc.code,
            "name": loc.name,
            "location_type": loc.location_type,
            "type_label": loc.get_location_type_display(),
            "parent_id": loc.parent_id,
            "path_label": get_location_path_label(loc),
            "temperature_min": str(loc.temperature_min) if loc.temperature_min is not None else None,
            "temperature_max": str(loc.temperature_max) if loc.temperature_max is not None else None,
            "direct_used_kg": str(direct_used),
            "total_used_kg": str(total_used),
            "direct_reserved_kg": str(direct_reserved),
            "total_reserved_kg": str(total_reserved),
            "total_free_kg": str(total_free),
            "reserved_lots_count": reserved_lots_count,
            "capacity_kg": str(cap) if cap is not None else None,
            "remaining_kg": str(rem) if rem is not None else None,
            "percent": pct,
            "state": state,
            "state_label": state_label,
            "direct_lots": direct_lots,
            "direct_lots_count": len(direct_lots),
            "total_lots_count": total_lots_count,
            "active_batches": active_batches_by_loc.get(loc.pk, []),
            "children": child_nodes,
            "children_count": len(child_nodes),
            "allowed_child_types": _allowed_children_for(loc.location_type),
            "balance_list_url": f"{reverse('inventory:balance_list')}?storage_location={loc.pk}",
            "lot_list_url": f"{reverse('inventory:lot_list')}?location={loc.pk}",
            "create_child_url": f"{reverse('catalog:storage_location_create')}?parent={loc.pk}",
            "detail_url": reverse("catalog:storage_location_detail", kwargs={"pk": loc.pk}),
        }

    freezers = []
    near_or_full = []
    total_used_all = Decimal("0.000")
    total_cap_all = Decimal("0.000")
    has_any_cap = False

    for root_loc in sorted(
        (
            loc
            for loc in all_locations.values()
            if loc.location_type in REFRIGERATOR_LOCATION_TYPES and loc.parent_id is None
        ),
        key=lambda x: x.code,
    ):
        node = _build_node(root_loc, set())
        freezers.append(node)
        total_used_all = (total_used_all + Decimal(node["total_used_kg"])).quantize(Decimal("0.001"))
        if node["capacity_kg"] is not None:
            total_cap_all = (total_cap_all + Decimal(node["capacity_kg"])).quantize(Decimal("0.001"))
            has_any_cap = True

    seen_warn_ids: set[int] = set()

    def _collect_warnings(node_dict: dict):
        if (
            node_dict["id"] not in seen_warn_ids
            and node_dict["capacity_kg"] is not None
            and node_dict["state"] in ("near", "full")
        ):
            seen_warn_ids.add(node_dict["id"])
            near_or_full.append(
                {
                    "id": node_dict["id"],
                    "code": node_dict["code"],
                    "name": node_dict["name"],
                    "type_label": node_dict["type_label"],
                    "used_kg": node_dict["total_used_kg"],
                    "capacity_kg": node_dict["capacity_kg"],
                    "remaining_kg": node_dict["remaining_kg"],
                    "percent": node_dict["percent"],
                    "state": node_dict["state"],
                    "state_label": node_dict["state_label"],
                }
            )
        for ch in node_dict.get("children") or []:
            _collect_warnings(ch)

    for root_node in freezers:
        _collect_warnings(root_node)

    return {
        "freezers": freezers,
        "freezers_count": len(freezers),
        "near_or_full": near_or_full,
        "has_capacity_warning": bool(near_or_full),
        "warning_message": "الثلاجات تقترب من السعة الكاملة." if near_or_full else "",
        "total_used_kg": str(total_used_all),
        "total_capacity_kg": str(total_cap_all) if has_any_cap else None,
        "server_now_iso": now.isoformat(),
        "server_time_str": now.strftime("%H:%M:%S"),
        "server_date_str": now.strftime("%Y-%m-%d"),
    }


def _parse_positive_qty(value, field="quantity") -> Decimal:
    try:
        qty = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise InventoryValidationError("صيغة الكمية غير صالحة.", field=field) from exc
    if not qty.is_finite() or qty <= Decimal("0"):
        raise InventoryValidationError("يجب أن تكون الكمية أكبر من صفر.", field=field)
    if qty.as_tuple().exponent < -3:
        raise InventoryValidationError("الكمية لا يمكن أن تتجاوز 3 منازل عشرية.", field=field)
    return qty.quantize(Decimal("0.001"))


def _validate_balance_location(location: StorageLocation, field_name: str, *, require_active: bool = False):
    if location is None:
        raise InventoryValidationError("موقع التخزين مطلوب.", field=field_name)
    if location.location_type not in BALANCE_LOCATION_TYPES:
        raise InventoryValidationError(
            "أرصدة المخزون مسموحة فقط في مواقع التبريد والتجميد (الفريزر، غرفة التبريد، الصف، حامل الرفوف، الرف، الطبلية، أو الموضع).",
            field=field_name,
        )
    if require_active and not location.is_active:
        raise InventoryValidationError("موقع التخزين المحدد غير نشط.", field=field_name)


def _get_location_subtree_ids_in_tx(root_id: int) -> list[int]:
    children_by_parent: dict[int, list[int]] = {}
    for pk, parent_id in StorageLocation.objects.values_list("pk", "parent_id"):
        if parent_id is not None:
            children_by_parent.setdefault(parent_id, []).append(pk)
    visited: set[int] = set()
    queue = [root_id]
    while queue:
        curr = queue.pop(0)
        if curr in visited:
            continue
        visited.add(curr)
        queue.extend(children_by_parent.get(curr, []))
    return list(visited)


def _get_location_used_kg_in_tx(loc_id: int) -> Decimal:
    loc_ids = _get_location_subtree_ids_in_tx(loc_id)
    used = (
        StockBalance.objects.filter(storage_location_id__in=loc_ids)
        .aggregate(total=Sum("quantity_on_hand"))["total"]
        or Decimal("0.000")
    )
    return used.quantize(Decimal("0.001"))


def _validate_location_capacity_in_tx(
    *,
    to_location: StorageLocation,
    quantity: Decimal,
    from_location: StorageLocation | None = None,
    field_name: str = "to_location",
):
    from_ancestor_ids: set[int] = set()
    if from_location is not None:
        curr_from = from_location
        seen_from: set[int] = set()
        while curr_from is not None and curr_from.pk not in seen_from:
            seen_from.add(curr_from.pk)
            from_ancestor_ids.add(curr_from.pk)
            curr_from = curr_from.parent

    curr_to = to_location
    seen_to: set[int] = set()
    while curr_to is not None and curr_to.pk not in seen_to:
        seen_to.add(curr_to.pk)
        if curr_to.pk not in from_ancestor_ids and curr_to.capacity_kg is not None:
            cap_kg = curr_to.capacity_kg.quantize(Decimal("0.001"))
            used_kg = _get_location_used_kg_in_tx(curr_to.pk)
            rem_kg = max(cap_kg - used_kg, Decimal("0.000")).quantize(Decimal("0.001"))
            if used_kg + quantity > cap_kg:
                raise InventoryValidationError(
                    f"لا يمكن إدخال {quantity} كجم لأنها تتجاوز السعة المتاحة في '{curr_to.code} - {curr_to.name}' "
                    f"(المشغول: {used_kg} من {cap_kg} كجم، والمتبقي: {rem_kg} كجم).",
                    field=field_name,
                )
        curr_to = curr_to.parent


def _increment_balance(stock_lot: StockLot, location: StorageLocation, quantity: Decimal, now) -> StockBalance:
    updated = StockBalance.objects.filter(
        stock_lot=stock_lot,
        storage_location=location,
    ).update(
        quantity_on_hand=F("quantity_on_hand") + quantity,
        updated_at=now,
    )
    if updated == 0:
        try:
            return StockBalance.objects.create(
                stock_lot=stock_lot,
                storage_location=location,
                quantity_on_hand=quantity,
                updated_at=now,
            )
        except IntegrityError:
            StockBalance.objects.filter(
                stock_lot=stock_lot,
                storage_location=location,
            ).update(
                quantity_on_hand=F("quantity_on_hand") + quantity,
                updated_at=now,
            )
    return StockBalance.objects.get(stock_lot=stock_lot, storage_location=location)


def _decrement_balance(stock_lot: StockLot, location: StorageLocation, quantity: Decimal, now) -> StockBalance:
    updated = StockBalance.objects.filter(
        stock_lot=stock_lot,
        storage_location=location,
        quantity_on_hand__gte=quantity,
    ).update(
        quantity_on_hand=F("quantity_on_hand") - quantity,
        updated_at=now,
    )
    if updated == 0:
        current = (
            StockBalance.objects.filter(stock_lot=stock_lot, storage_location=location)
            .values_list("quantity_on_hand", flat=True)
            .first()
        )
        available = current if current is not None else Decimal("0.000")
        raise InventoryValidationError(
            f"الرصيد المتاح للبالتة ({stock_lot.lot_code}) في الموقع ({location.code}) هو {available} كجم ولا يكفي لخصم {quantity} كجم.",
            field="quantity",
        )
    return StockBalance.objects.get(stock_lot=stock_lot, storage_location=location)


def post_receipt_in_tx(
    *,
    stock_lot: StockLot,
    to_location: StorageLocation,
    quantity,
    performed_by,
    occurred_at=None,
    notes: str | None = None,
) -> StockMovement:
    """Internal helper executed inside an active immediate transaction."""
    if stock_lot is None:
        raise InventoryValidationError("بالتة المخزون مطلوب.", field="stock_lot")
    _validate_balance_location(to_location, "to_location", require_active=True)
    qty = _parse_positive_qty(quantity)
    _validate_location_capacity_in_tx(
        to_location=to_location,
        quantity=qty,
        from_location=None,
        field_name="quantity",
    )
    now = occurred_at or timezone.now()

    movement = StockMovement(
        stock_lot=stock_lot,
        movement_type=MovementType.RECEIPT,
        from_location=None,
        to_location=to_location,
        quantity=qty,
        occurred_at=now,
        sales_invoice_item=None,
        reversal_of=None,
        performed_by=performed_by,
        created_by=performed_by,
        notes=(notes or "").strip() or None,
    )
    movement.full_clean()
    movement.save()
    _increment_balance(stock_lot, to_location, qty, now)
    return movement


def post_receipt(
    *,
    stock_lot: StockLot,
    to_location: StorageLocation,
    quantity,
    performed_by,
    occurred_at=None,
    notes: str | None = None,
) -> StockMovement:
    return run_in_immediate_tx(
        lambda: post_receipt_in_tx(
            stock_lot=stock_lot,
            to_location=to_location,
            quantity=quantity,
            performed_by=performed_by,
            occurred_at=occurred_at,
            notes=notes,
        )
    )


def post_transfer(
    *,
    stock_lot: StockLot,
    from_location: StorageLocation,
    to_location: StorageLocation,
    quantity,
    performed_by,
    occurred_at=None,
    notes: str | None = None,
) -> StockMovement:
    def _tx():
        if stock_lot is None:
            raise InventoryValidationError("بالتة المخزون مطلوب.", field="stock_lot")
        _validate_balance_location(from_location, "from_location", require_active=False)
        _validate_balance_location(to_location, "to_location", require_active=True)
        if from_location.pk == to_location.pk:
            raise InventoryValidationError(
                "يجب أن يختلف موقع الوجهة عن موقع المصدر في التحويل.",
                field="to_location",
            )
        qty = _parse_positive_qty(quantity)
        _validate_location_capacity_in_tx(
            to_location=to_location,
            quantity=qty,
            from_location=from_location,
            field_name="to_location",
        )
        now = occurred_at or timezone.now()

        _decrement_balance(stock_lot, from_location, qty, now)
        _increment_balance(stock_lot, to_location, qty, now)

        movement = StockMovement(
            stock_lot=stock_lot,
            movement_type=MovementType.TRANSFER,
            from_location=from_location,
            to_location=to_location,
            quantity=qty,
            occurred_at=now,
            sales_invoice_item=None,
            reversal_of=None,
            performed_by=performed_by,
            created_by=performed_by,
            notes=(notes or "").strip() or None,
        )
        movement.full_clean()
        movement.save()
        return movement

    return run_in_immediate_tx(_tx)


def post_adjustment(
    *,
    stock_lot: StockLot,
    quantity,
    performed_by,
    from_location: StorageLocation | None = None,
    to_location: StorageLocation | None = None,
    occurred_at=None,
    notes: str | None = None,
) -> StockMovement:
    def _tx():
        if stock_lot is None:
            raise InventoryValidationError("بالتة المخزون مطلوب.", field="stock_lot")
        if (from_location is None and to_location is None) or (
            from_location is not None and to_location is not None
        ):
            raise InventoryValidationError(
                "التسوية المخزونية تتطلب تحديد موقع واحد فقط: إما (من موقع) للخصم أو (إلى موقع) للإضافة."
            )
        qty = _parse_positive_qty(quantity)
        _validate_location_capacity_in_tx(
            to_location=to_location,
            quantity=qty,
            from_location=from_location,
            field_name="to_location",
        )
        now = occurred_at or timezone.now()

        if from_location is not None:
            _validate_balance_location(from_location, "from_location", require_active=False)
            _decrement_balance(stock_lot, from_location, qty, now)
        else:
            _validate_balance_location(to_location, "to_location", require_active=True)
            _validate_location_capacity_in_tx(
                to_location=to_location,
                quantity=qty,
                from_location=None,
                field_name="quantity",
            )
            _increment_balance(stock_lot, to_location, qty, now)

        movement = StockMovement(
            stock_lot=stock_lot,
            movement_type=MovementType.ADJUSTMENT,
            from_location=from_location,
            to_location=to_location,
            quantity=qty,
            occurred_at=now,
            sales_invoice_item=None,
            reversal_of=None,
            performed_by=performed_by,
            created_by=performed_by,
            notes=(notes or "").strip() or None,
        )
        movement.full_clean()
        movement.save()
        return movement

    return run_in_immediate_tx(_tx)


def post_sale_issue(
    *,
    stock_lot: StockLot,
    from_location: StorageLocation,
    sales_invoice_item,
    quantity,
    performed_by,
    occurred_at=None,
    notes: str | None = None,
) -> StockMovement:
    def _tx():
        if stock_lot is None:
            raise InventoryValidationError("بالتة المخزون مطلوب.", field="stock_lot")
        if sales_invoice_item is None:
            raise InventoryValidationError("بند فاتورة البيع مطلوب.", field="sales_invoice_item")
        _validate_balance_location(from_location, "from_location", require_active=False)
        qty = _parse_positive_qty(quantity)

        try:
            lot = StockLot.objects.select_related("product").get(pk=stock_lot.pk)
        except StockLot.DoesNotExist as exc:
            raise InventoryValidationError("بالتة المخزون المحدد غير موجود.", field="stock_lot") from exc

        if lot.status != StockLotStatus.AVAILABLE:
            raise InventoryValidationError(
                "لا يمكن الصرف للبيع إلا من بالتة حالته «متاح».",
                field="stock_lot",
            )

        try:
            inv_item = SalesInvoiceItem.objects.select_related("sales_invoice", "product").get(
                pk=sales_invoice_item.pk
            )
        except SalesInvoiceItem.DoesNotExist as exc:
            raise InventoryValidationError("بند فاتورة البيع المحدد غير موجود.", field="sales_invoice_item") from exc

        invoice = inv_item.sales_invoice
        if invoice.status != InvoiceStatus.APPROVED:
            raise InventoryValidationError(
                "لا يجوز الصرف للبيع إلا لفاتورة مبيعات معتمدة (APPROVED).",
                field="sales_invoice_item",
            )
        if lot.product_id != inv_item.product_id:
            raise InventoryValidationError(
                "منتج البالتة لا يطابق منتج بند فاتورة البيع.",
                field="stock_lot",
            )
        if inv_item.stock_lot_id and lot.pk != inv_item.stock_lot_id:
            raise InventoryValidationError(
                f"هذا البند مخصّص للصرف من البالتة ({inv_item.stock_lot.lot_code}) المحدد في الفاتورة.",
                field="stock_lot",
            )
        if inv_item.storage_location_id:
            root_from = get_location_root_refrigerator(from_location)
            if (
                from_location.pk != inv_item.storage_location_id
                and (root_from is None or root_from.pk != inv_item.storage_location_id)
            ):
                raise InventoryValidationError(
                    f"هذا البند مخصّص للصرف من الموقع ({inv_item.storage_location.code}) المحدد في الفاتورة.",
                    field="from_location",
                )

        rem_mod = qty % lot.product.net_weight_per_box
        if rem_mod != Decimal("0"):
            has_sep_match = lot.boxes.filter(is_separate=True, weight_kg=rem_mod).exists() or (
                lot.boxes.filter(is_separate=True, weight_kg=qty).exists()
            )
            has_flex_range = (
                lot.product.min_box_weight is not None
                or lot.product.max_box_weight is not None
            )
            if not (has_sep_match or has_flex_range):
                raise InventoryValidationError(
                    f"الكمية المنصرفة ({qty} كجم) يجب أن تكون من مضاعفات صافي وزن الصندوق للمنتج ({lot.product.net_weight_per_box} كجم).",
                    field="quantity",
                )

        issued_total = (
            StockMovement.objects.filter(
                sales_invoice_item=inv_item,
                movement_type=MovementType.SALE_ISSUE,
            ).aggregate(total=Sum("quantity"))["total"]
            or Decimal("0.000")
        )
        reversed_total = (
            StockMovement.objects.filter(
                sales_invoice_item=inv_item,
                movement_type=MovementType.REVERSAL,
                reversal_of__movement_type=MovementType.SALE_ISSUE,
            ).aggregate(total=Sum("quantity"))["total"]
            or Decimal("0.000")
        )
        net_dispatched = issued_total - reversed_total
        if net_dispatched + qty > inv_item.quantity:
            remaining = inv_item.quantity - net_dispatched
            raise InventoryValidationError(
                f"الكمية المطلوبة ({qty} كجم) تتجاوز الكمية المتبقية للصرف في بند الفاتورة ({remaining} كجم).",
                field="quantity",
            )

        now = occurred_at or timezone.now()
        _decrement_balance(lot, from_location, qty, now)

        movement = StockMovement(
            stock_lot=lot,
            movement_type=MovementType.SALE_ISSUE,
            from_location=from_location,
            to_location=None,
            quantity=qty,
            occurred_at=now,
            sales_invoice_item=inv_item,
            reversal_of=None,
            performed_by=performed_by,
            created_by=performed_by,
            notes=(notes or "").strip() or None,
        )
        movement.full_clean()
        movement.save()
        return movement

    return run_in_immediate_tx(_tx)


def post_reversal(
    *,
    original_movement: StockMovement,
    performed_by,
    occurred_at=None,
    notes: str | None = None,
) -> StockMovement:
    def _tx():
        if original_movement is None:
            raise InventoryValidationError("الحركة الأصلية مطلوبة للعكس.")

        orig = StockMovement.objects.select_related(
            "stock_lot", "from_location", "to_location", "sales_invoice_item"
        ).get(pk=original_movement.pk)

        if orig.movement_type == MovementType.REVERSAL:
            raise InventoryValidationError("لا يمكن عكس حركة عكس (REVERSAL) أخرى.")
        if orig.movement_type == MovementType.RECEIPT and orig.stock_lot.production_batch_id is not None:
            raise InventoryValidationError(
                "لا يمكن عكس حركة الاستلام الأولية الناتجة عن دفعة إنتاج؛ استخدم التسوية المخزونية أو تغيير حالة البالتة."
            )

        if StockMovement.objects.filter(reversal_of=orig).exists():
            raise InventoryValidationError("تم عكس هذه الحركة مسبقاً؛ لا يمكن عكس الحركة أكثر من مرة.")

        rev_from = orig.to_location
        rev_to = orig.from_location
        now = occurred_at or timezone.now()

        if rev_from is not None:
            _validate_balance_location(rev_from, "from_location", require_active=False)
            _decrement_balance(orig.stock_lot, rev_from, orig.quantity, now)
        if rev_to is not None:
            _validate_balance_location(rev_to, "to_location", require_active=False)
            _increment_balance(orig.stock_lot, rev_to, orig.quantity, now)

        reversal = StockMovement(
            stock_lot=orig.stock_lot,
            movement_type=MovementType.REVERSAL,
            from_location=rev_from,
            to_location=rev_to,
            quantity=orig.quantity,
            occurred_at=now,
            sales_invoice_item=orig.sales_invoice_item,
            reversal_of=orig,
            performed_by=performed_by,
            created_by=performed_by,
            notes=(notes or "").strip() or f"عكس للحركة #{orig.pk}",
        )
        reversal.full_clean()
        reversal.save()
        return reversal

    return run_in_immediate_tx(_tx)


def reconcile_stock_balance(stock_lot: StockLot, storage_location: StorageLocation) -> tuple[Decimal, Decimal, bool]:
    """Compare physical StockBalance against signed sum of StockMovements."""
    in_sum = (
        StockMovement.objects.filter(stock_lot=stock_lot, to_location=storage_location)
        .aggregate(total=Sum("quantity"))["total"]
        or Decimal("0.000")
    )
    out_sum = (
        StockMovement.objects.filter(stock_lot=stock_lot, from_location=storage_location)
        .aggregate(total=Sum("quantity"))["total"]
        or Decimal("0.000")
    )
    ledger_qty = in_sum - out_sum
    balance_qty = (
        StockBalance.objects.filter(stock_lot=stock_lot, storage_location=storage_location)
        .values_list("quantity_on_hand", flat=True)
        .first()
    )
    if balance_qty is None:
        balance_qty = Decimal("0.000")
    return balance_qty, ledger_qty, balance_qty == ledger_qty
