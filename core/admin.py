from django.contrib import admin
from .models import *

# Register your models here.
admin.site.register(Currency)
admin.site.register(ExchangeRate)
admin.site.register(UnitOfMeasure)
admin.site.register(UnitConversion)
admin.site.register(FishSpecies)
admin.site.register(FishSize)
admin.site.register(FishGrade)
admin.site.register(Product)
admin.site.register(PackagingType)
admin.site.register(ProductPackaging)
admin.site.register(Warehouse)
admin.site.register(StorageLocation)
admin.site.register(ExpenseCategory)
admin.site.register(PaymentMethod)
admin.site.register(OperationStatus)

