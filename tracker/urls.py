# tracker/urls.py
from django.urls import path
from . import views

urlpatterns = [
    # Основная страница
    path('', views.index, name='index'),

    # API для управления сменой
    path('api/shift/start/', views.start_shift, name='start_shift'),
    path('api/shift/pause/', views.pause_toggle, name='pause_toggle'),
    path('api/shift/end/', views.end_shift, name='end_shift'),
    path('api/shift/update-order/', views.update_order_count, name='update_order_count'),
    path('api/shift/update-time/', views.update_shift_time, name='update_shift_time'),
    path('api/shift/save-edited/', views.save_edited_shift, name='save_edited_shift'),
    path('api/shift/delete/', views.delete_shift, name='delete_shift'),

    # API для настроек
    path('api/settings/get/', views.get_settings, name='get_settings'),
    path('api/settings/save/', views.save_settings, name='save_settings'),
    path('api/settings/toggle-dark-mode/', views.toggle_dark_mode, name='toggle_dark_mode'),
    
    # API для календаря
    path('api/calendar/get-data/', views.get_calendar_data, name='get_calendar_data'),
    path('api/shift/details/', views.get_shift_details, name='get_shift_details'),
    
    # API для статистики
    path('api/stats/get/', views.get_stats, name='get_stats'),

    # Экспорт данных
    path('export/', views.export_data, name='export_data'),
]