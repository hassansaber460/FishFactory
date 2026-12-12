from django.contrib import admin, messages
from django.core.exceptions import ValidationError

from receiving.forms import (
    QualityInspectionForm,
    QualityInspectionItemForm,
    ReceivingBatchForm,
)
from receiving.models import (
    QualityInspection,
    QualityInspectionItem,
    ReceivingBatch,
    ReceivingBatchStatus,
)
from receiving.services import (
    ReceivingProtectedError,
    ReceivingValidationError,
    complete_receiving_batch,
    create_inspection_item,
    create_quality_inspection,
    create_receiving_batch,
    delete_inspection_item,
    delete_quality_inspection,
    delete_receiving_batch,
    is_batch_consumed_in_production,
    is_inspection_consumed_in_production,
    update_inspection_item,
    update_quality_inspection,
    update_receiving_batch,
)


class ReceivingBatchAdminForm(ReceivingBatchForm):
    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        if self.instance.pk and self.instance.status != ReceivingBatchStatus.IN_PROGRESS:
            raise ValidationError("لا يمكن تعديل دفعة استلام مكتملة.")
        if self.instance.pk and is_batch_consumed_in_production(self.instance):
            raise ValidationError(
                "لا يمكن تعديل دفعة الاستلام بعد استهلاك أحد بنود فحصها في الإنتاج."
            )
        return cleaned


class QualityInspectionAdminForm(QualityInspectionForm):
    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        if (
            self.instance.pk
            and self.instance.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS
        ):
            raise ValidationError("لا يمكن تعديل فحص جودة تابع لدفعة استلام مكتملة.")
        if self.instance.pk and is_inspection_consumed_in_production(self.instance):
            raise ValidationError(
                "لا يمكن تعديل فحص الجودة بعد استهلاك أحد بنوده في الإنتاج."
            )
        return cleaned


class QualityInspectionItemAdminForm(QualityInspectionItemForm):
    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        if (
            self.instance.pk
            and self.instance.quality_inspection.receiving_batch.status
            != ReceivingBatchStatus.IN_PROGRESS
        ):
            raise ValidationError("لا يمكن تعديل بند فحص تابع لدفعة استلام مكتملة.")
        species = cleaned.get("fish_species")
        if species is not None and not species.is_active:
            if not self.instance.pk or species.pk != self.instance.fish_species_id:
                self.add_error("fish_species", "نوع السمك المحدد غير نشط.")
        return cleaned


@admin.register(ReceivingBatch)
class ReceivingBatchAdmin(admin.ModelAdmin):
    form = ReceivingBatchAdminForm
    list_display = (
        "batch_code",
        "supplier",
        "status",
        "trip_reference",
        "delivery_note_no",
        "received_at",
        "completed_at",
    )
    list_filter = ("status", "supplier")
    search_fields = ("batch_code", "supplier__name", "trip_reference", "delivery_note_no")
    readonly_fields = (
        "status",
        "completed_at",
        "completed_by",
        "created_by",
        "created_at",
        "updated_at",
    )
    actions = ["complete_selected_batches"]

    @admin.action(description="إتمام دفعات الاستلام المحددة")
    def complete_selected_batches(self, request, queryset):
        completed_count = 0
        for batch in queryset:
            try:
                complete_receiving_batch(batch, completed_by=request.user)
                completed_count += 1
            except ReceivingValidationError as exc:
                self.message_user(
                    request,
                    f"دفعة '{batch.batch_code}': {exc.message}",
                    level=messages.ERROR,
                )
        if completed_count:
            self.message_user(
                request,
                f"تم إتمام {completed_count} دفعة/دفعات استلام بنجاح.",
                level=messages.SUCCESS,
            )

    def has_change_permission(self, request, obj=None):
        if obj is not None and (
            obj.status != ReceivingBatchStatus.IN_PROGRESS
            or is_batch_consumed_in_production(obj)
        ):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (
            obj.status != ReceivingBatchStatus.IN_PROGRESS
            or obj.quality_inspections.exists()
        ):
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for batch in objs:
            if batch.status != ReceivingBatchStatus.IN_PROGRESS:
                protected.append(f"دفعة الاستلام '{batch.batch_code}' مكتملة ولا يمكن حذفها.")
            elif batch.quality_inspections.exists():
                protected.append(f"دفعة الاستلام '{batch.batch_code}' مرتبطة بفحوصات جودة مسجلة.")
        return deletable_objects, model_count, perms_needed, protected

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_receiving_batch(obj, **form.cleaned_data)
        else:
            saved = create_receiving_batch(**form.cleaned_data, created_by=request.user)
        obj.pk = saved.pk

    def delete_model(self, request, obj):
        try:
            delete_receiving_batch(obj)
        except ReceivingProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for batch in queryset:
            self.delete_model(request, batch)


@admin.register(QualityInspection)
class QualityInspectionAdmin(admin.ModelAdmin):
    form = QualityInspectionAdminForm
    list_display = ("id", "receiving_batch", "inspection_date", "inspected_by", "arrival_temperature")
    list_filter = ("inspected_by",)
    search_fields = ("receiving_batch__batch_code", "receiving_batch__supplier__name", "notes")
    readonly_fields = ("created_by", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        if obj is not None and (
            obj.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS
            or is_inspection_consumed_in_production(obj)
        ):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (
            obj.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS
            or obj.items.exists()
        ):
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for insp in objs:
            if insp.receiving_batch.status != ReceivingBatchStatus.IN_PROGRESS:
                protected.append(
                    f"فحص الجودة 'QI-{insp.pk}' تابع لدفعة استلام مكتملة ولا يمكن حذفه."
                )
            elif insp.items.exists():
                protected.append(f"فحص الجودة 'QI-{insp.pk}' يحتوي على بنود فحص مسجلة.")
        return deletable_objects, model_count, perms_needed, protected

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_quality_inspection(obj, **form.cleaned_data)
        else:
            saved = create_quality_inspection(**form.cleaned_data, created_by=request.user)
        obj.pk = saved.pk

    def delete_model(self, request, obj):
        try:
            delete_quality_inspection(obj)
        except ReceivingProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for insp in queryset:
            self.delete_model(request, insp)


@admin.register(QualityInspectionItem)
class QualityInspectionItemAdmin(admin.ModelAdmin):
    form = QualityInspectionItemAdminForm
    list_display = (
        "id",
        "quality_inspection",
        "fish_species",
        "received_quantity",
        "accepted_quantity",
        "rejected_quantity",
        "waste_quantity",
    )
    list_filter = ("fish_species",)
    list_select_related = ("quality_inspection", "quality_inspection__receiving_batch", "fish_species")
    search_fields = ("quality_inspection__receiving_batch__batch_code", "fish_species__name_ar")
    readonly_fields = ("created_by", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        if (
            obj is not None
            and obj.quality_inspection.receiving_batch.status
            != ReceivingBatchStatus.IN_PROGRESS
        ):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and (
            obj.quality_inspection.receiving_batch.status
            != ReceivingBatchStatus.IN_PROGRESS
            or obj.production_inputs.exists()
        ):
            return False
        return super().has_delete_permission(request, obj)

    def get_deleted_objects(self, objs, request):
        deletable_objects, model_count, perms_needed, protected = super().get_deleted_objects(
            objs, request
        )
        for item in objs:
            if (
                item.quality_inspection.receiving_batch.status
                != ReceivingBatchStatus.IN_PROGRESS
            ):
                protected.append(
                    f"بند الفحص 'QII-{item.pk}' تابع لدفعة استلام مكتملة ولا يمكن حذفه."
                )
            elif item.production_inputs.exists():
                protected.append(f"بند الفحص 'QII-{item.pk}' مرتبط بمدخلات دفعات إنتاج.")
        return deletable_objects, model_count, perms_needed, protected

    def save_model(self, request, obj, form, change):
        if change:
            saved = update_inspection_item(obj, **form.cleaned_data)
        else:
            saved = create_inspection_item(**form.cleaned_data, created_by=request.user)
        obj.pk = saved.pk

    def delete_model(self, request, obj):
        try:
            delete_inspection_item(obj)
        except ReceivingProtectedError as exc:
            self.message_user(request, str(exc), level=messages.ERROR)

    def delete_queryset(self, request, queryset):
        for item in queryset:
            self.delete_model(request, item)
