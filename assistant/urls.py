from django.urls import path

from assistant import views

app_name = "assistant"

urlpatterns = [
    path("", views.chat_home_view, name="chat"),
    path("messages/older/", views.chat_older_messages_view, name="older_messages"),
    path("c/<int:pk>/", views.chat_conversation_view, name="conversation"),
    path("conversations/new/", views.chat_new_conversation_view, name="new_conversation"),
    path("conversations/<int:pk>/delete/", views.chat_delete_conversation_view, name="delete_conversation"),
    path("send/", views.chat_send_message_view, name="send_message"),
    path("reports/<int:pk>/", views.dynamic_report_detail_view, name="dynamic_report_detail"),
    path("reports/<int:pk>/export/<str:fmt>/", views.dynamic_report_export_view, name="dynamic_report_export"),
    path("messages/<int:pk>/feedback/", views.message_feedback_view, name="message_feedback"),
    path("messages/<int:pk>/export/<str:fmt>/", views.message_export_view, name="message_export"),
    path("quality/", views.quality_dashboard_view, name="quality_dashboard"),
    path("quality/<int:pk>/update/", views.quality_case_update_view, name="quality_case_update"),
    path("schema-coverage/", views.schema_coverage_view, name="schema_coverage"),
]
