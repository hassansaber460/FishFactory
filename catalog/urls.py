from django.urls import path

from catalog import views

app_name = "catalog"

urlpatterns = [
    path("", views.CatalogDashboardView.as_view(), name="dashboard"),
    # Currencies
    path("currencies/", views.CurrencyListView.as_view(), name="currency_list"),
    path("currencies/create/", views.CurrencyCreateView.as_view(), name="currency_create"),
    path("currencies/<int:pk>/", views.CurrencyDetailView.as_view(), name="currency_detail"),
    path("currencies/<int:pk>/edit/", views.CurrencyUpdateView.as_view(), name="currency_update"),
    path("currencies/<int:pk>/delete/", views.CurrencyDeleteView.as_view(), name="currency_delete"),
    # Exchange Rates (Immutable history: list, create, detail only)
    path("exchange-rates/", views.ExchangeRateListView.as_view(), name="exchange_rate_list"),
    path("exchange-rates/create/", views.ExchangeRateCreateView.as_view(), name="exchange_rate_create"),
    path("exchange-rates/sync/", views.exchange_rate_sync_now_view, name="exchange_rate_sync"),
    path("exchange-rates/<int:pk>/", views.ExchangeRateDetailView.as_view(), name="exchange_rate_detail"),
    # Units of Measure
    path("units/", views.UnitOfMeasureListView.as_view(), name="unit_list"),
    path("units/create/", views.UnitOfMeasureCreateView.as_view(), name="unit_create"),
    path("units/<int:pk>/", views.UnitOfMeasureDetailView.as_view(), name="unit_detail"),
    path("units/<int:pk>/edit/", views.UnitOfMeasureUpdateView.as_view(), name="unit_update"),
    path("units/<int:pk>/delete/", views.UnitOfMeasureDeleteView.as_view(), name="unit_delete"),
    # Fish Species
    path("species/", views.FishSpeciesListView.as_view(), name="species_list"),
    path("species/create/", views.FishSpeciesCreateView.as_view(), name="species_create"),
    path("species/<int:pk>/", views.FishSpeciesDetailView.as_view(), name="species_detail"),
    path("species/<int:pk>/edit/", views.FishSpeciesUpdateView.as_view(), name="species_update"),
    path("species/<int:pk>/toggle-active/", views.toggle_species_active_view, name="species_toggle_active"),
    # Sizes
    path("sizes/", views.SizeListView.as_view(), name="size_list"),
    path("sizes/create/", views.SizeCreateView.as_view(), name="size_create"),
    path("sizes/<int:pk>/", views.SizeDetailView.as_view(), name="size_detail"),
    path("sizes/<int:pk>/edit/", views.SizeUpdateView.as_view(), name="size_update"),
    path("sizes/<int:pk>/delete/", views.SizeDeleteView.as_view(), name="size_delete"),
    # Fish Sizes
    path("fish-sizes/", views.FishSizeListView.as_view(), name="fish_size_list"),
    path("fish-sizes/create/", views.FishSizeCreateView.as_view(), name="fish_size_create"),
    path("fish-sizes/<int:pk>/", views.FishSizeDetailView.as_view(), name="fish_size_detail"),
    path("fish-sizes/<int:pk>/edit/", views.FishSizeUpdateView.as_view(), name="fish_size_update"),
    path("fish-sizes/<int:pk>/delete/", views.FishSizeDeleteView.as_view(), name="fish_size_delete"),
    # Fish Grades
    path("grades/", views.FishGradeListView.as_view(), name="grade_list"),
    path("grades/create/", views.FishGradeCreateView.as_view(), name="grade_create"),
    path("grades/<int:pk>/", views.FishGradeDetailView.as_view(), name="grade_detail"),
    path("grades/<int:pk>/edit/", views.FishGradeUpdateView.as_view(), name="grade_update"),
    path("grades/<int:pk>/toggle-active/", views.toggle_grade_active_view, name="grade_toggle_active"),
    # Products
    path("products/", views.ProductListView.as_view(), name="product_list"),
    path("products/create/", views.ProductCreateView.as_view(), name="product_create"),
    path("products/<int:pk>/", views.ProductDetailView.as_view(), name="product_detail"),
    path("products/<int:pk>/edit/", views.ProductUpdateView.as_view(), name="product_update"),
    path("products/<int:pk>/toggle-active/", views.toggle_product_active_view, name="product_toggle_active"),
    path("prices/", views.product_price_list_view, name="product_price_list"),
    # Storage Locations
    path("storage-locations/", views.StorageLocationListView.as_view(), name="storage_location_list"),
    path("storage-locations/create/", views.StorageLocationCreateView.as_view(), name="storage_location_create"),
    path("storage-locations/<int:pk>/", views.StorageLocationDetailView.as_view(), name="storage_location_detail"),
    path("storage-locations/<int:pk>/edit/", views.StorageLocationUpdateView.as_view(), name="storage_location_update"),
    path("storage-locations/<int:pk>/delete/", views.StorageLocationDeleteView.as_view(), name="storage_location_delete"),
    path(
        "storage-locations/<int:pk>/toggle-active/",
        views.toggle_storage_location_active_view,
        name="storage_location_toggle_active",
    ),
]
