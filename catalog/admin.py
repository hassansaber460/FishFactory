from django.contrib import admin
from .models import *

# Register your models here.
admin.site.register(Currency)
admin.site.register(UnitOfMeasure)
admin.site.register(StorageLocation)
admin.site.register(ExchangeRate)
admin.site.register(FishSpecies)
admin.site.register(Size)
admin.site.register(FishSize)
admin.site.register(FishGrade)
admin.site.register(Product)

