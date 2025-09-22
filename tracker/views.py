from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST, require_GET
from django.utils import timezone
from datetime import timedelta, time, datetime, date
import json

from .models import UserSettings, Tariff, Shift, User
from .utils import (
    calculate_worked_hours, format_time, get_current_date_string,
    date_to_yyyymmdd, yyyymmdd_to_date, get_shift_data_for_display,
    calculate_shift_earnings, calculate_stats_for_range,
    generate_excel_export
)

# --- Вспомогательные функции (могут быть вынесены в отдельный utils.py) ---
# На первое время оставим здесь, потом перенесем в tracker/utils.py

# Function to get or create UserSettings for a given user
def get_user_settings(user):
    settings, created = UserSettings.objects.get_or_create(user=user)
    if created:
        # Create default tariffs for new users
        Tariff.objects.create(user=user, label='За заказ', rate=100.00, count_in_total=True, apply_per_order=True)
        Tariff.objects.create(user=user, label='0-2 км', rate=25.00, count_in_total=True, apply_per_order=False)
        Tariff.objects.create(user=user, label='2-4 км', rate=40.00, count_in_total=True, apply_per_order=False)
        Tariff.objects.create(user=user, label='4-5 км', rate=60.00, count_in_total=True, apply_per_order=False)
        Tariff.objects.create(user=user, label='5-7 км', rate=80.00, count_in_total=True, apply_per_order=False)

    return settings

# --- Основные представления Django ---

@login_required
def index(request):
    """
    Renders the main application page.
    Loads current shift data and user settings.
    """
    user = request.user
    settings = get_user_settings(user)
    today = timezone.localdate()

    try:
        current_shift = Shift.objects.get(user=user, date=today)
    except Shift.DoesNotExist:
        current_shift = None

    context = {
        'initial_settings': {
            'hourlyRate': float(settings.hourly_rate),
            'breakDuration': float(settings.break_duration),
            'darkMode': settings.dark_mode,
            'rates': [
                {'id': tariff.id, 'label': tariff.label, 'rate': float(tariff.rate), 'countInTotal': tariff.count_in_total, 'applyPerOrder': tariff.apply_per_order}
                for tariff in user.tariffs.all().order_by('id')
            ]
        },
        'initial_shift': {
            'startTime': format_time(current_shift.start_time) if current_shift and current_shift.start_time else '--:--',
            'endTime': format_time(current_shift.end_time) if current_shift and current_shift.end_time else '--:--',
            'isPaused': False, # This will be dynamic on the frontend
            'pauses': current_shift.get_pauses() if current_shift else [],
            'orders': current_shift.get_orders() if current_shift else {},
            'date': date_to_yyyymmdd(today)
        }
    }
    return render(request, 'tracker/index.html', context)

# --- API Endpoints for Shift Management ---

@login_required
@require_POST
def start_shift(request):
    user = request.user
    today = timezone.localdate()
    now = timezone.localtime().time()

    # Загружаем данные из тела запроса, так как фронтенд шлет JSON
    try:
        data = json.loads(request.body) if request.body else {}
    except json.JSONDecodeError:
        data = {}

    # Получаем флаг сброса из загруженных данных
    force_reset = data.get('force_reset', False)

    shift, created = Shift.objects.get_or_create(user=user, date=today)
    
    # Проверяем, используя флаг из JSON, а не из request.POST
    if not created and shift.start_time and not force_reset:
        return JsonResponse({'status': 'error', 'message': 'Смена уже начата.'}, status=400)

    # Сбрасываем смену, если она уже существует, или создаем новую
    shift.start_time = now
    shift.end_time = None
    shift.pauses_json = '[]'
    shift.orders_json = '{}'
    shift.earnings = 0
    shift.worked_hours = 0
    shift.save()

    settings = get_user_settings(user)
    current_shift_data = get_shift_data_for_display(shift, settings)

    return JsonResponse({
        'status': 'success',
        'message': 'Смена начата.',
        'shift_data': current_shift_data
    })

@login_required
@require_POST
def pause_toggle(request):
    user = request.user
    today = timezone.localdate()
    now = timezone.localtime().time()

    shift = get_object_or_404(Shift, user=user, date=today)

    if not shift.start_time or shift.end_time:
        return JsonResponse({'status': 'error', 'message': 'Смена не активна.'}, status=400)

    pauses = shift.get_pauses()
    is_paused = False

    if pauses and pauses[-1].get('end') is None: # Currently paused
        pauses[-1]['end'] = format_time(now)
        is_paused = False
        message = 'Смена продолжена.'
    else: # Not paused
        pauses.append({'start': format_time(now), 'end': None})
        is_paused = True
        message = 'Смена на паузе.'
    
    shift.set_pauses(pauses)
    shift.save()

    settings = get_user_settings(user)
    current_shift_data = get_shift_data_for_display(shift, settings, is_paused=is_paused)

    return JsonResponse({
        'status': 'success',
        'message': message,
        'isPaused': is_paused,
        'shift_data': current_shift_data
    })

@login_required
@require_POST
def end_shift(request):
    user = request.user
    today = timezone.localdate()
    now = timezone.localtime().time()

    shift = get_object_or_404(Shift, user=user, date=today)

    if not shift.start_time:
        return JsonResponse({'status': 'error', 'message': 'Сначала начните смену.'}, status=400)
    if shift.end_time and not request.POST.get('force_reset'):
        return JsonResponse({'status': 'error', 'message': 'Смена уже завершена.'}, status=400)
    
    # If currently paused, end the last pause
    pauses = shift.get_pauses()
    if pauses and pauses[-1].get('end') is None:
        pauses[-1]['end'] = format_time(now)
        shift.set_pauses(pauses)

    shift.end_time = now
    
    settings = get_user_settings(user)
    shift.worked_hours, shift.overtime_hours, shift.total_actual_hours = calculate_worked_hours(
        shift.start_time, shift.end_time, settings.break_duration, shift.get_pauses()
    )
    shift.earnings = calculate_shift_earnings(
        shift.worked_hours, shift.get_orders(), settings, user.tariffs.all()
    )
    shift.save()

    current_shift_data = get_shift_data_for_display(shift, settings)

    return JsonResponse({
        'status': 'success',
        'message': 'Смена успешно завершена!',
        'shift_data': current_shift_data
    })

@login_required
@require_POST
def update_order_count(request):
    user = request.user
    data = json.loads(request.body)
    tariff_id = data.get('tariffId')
    action = data.get('action') # 'add' or 'remove'
    shift_date_str = data.get('shiftDate', date_to_yyyymmdd(timezone.localdate()))

    tariff = get_object_or_404(Tariff, id=tariff_id, user=user)
    shift = get_object_or_404(Shift, user=user, date=yyyymmdd_to_date(shift_date_str))

    # Basic validation for editing during active shift (not paused, not ended)
    if not shift.end_time and shift.start_time and not shift.get_pauses(): # Active shift, not paused
        pass # Allow changes
    elif shift_date_str == date_to_yyyymmdd(timezone.localdate()):
        return JsonResponse({'status': 'error', 'message': 'Изменять заказы можно только во время активной, не на паузе, смены или в режиме редактирования.'}, status=400)

    orders = shift.get_orders()
    current_count = orders.get(str(tariff.id), 0) # Keys are strings when deserialized from JSON

    if action == 'add':
        orders[str(tariff.id)] = current_count + 1
    elif action == 'remove' and current_count > 0:
        orders[str(tariff.id)] = current_count - 1
    
    shift.set_orders(orders)

    settings = get_user_settings(user)
    shift.worked_hours, shift.overtime_hours, shift.total_actual_hours = calculate_worked_hours(
        shift.start_time, shift.end_time, settings.break_duration, shift.get_pauses()
    )
    shift.earnings = calculate_shift_earnings(
        shift.worked_hours, shift.get_orders(), settings, user.tariffs.all()
    )
    shift.save()
    
    current_shift_data = get_shift_data_for_display(shift, settings)

    return JsonResponse({
        'status': 'success',
        'message': 'Количество заказов обновлено.',
        'shift_data': current_shift_data
    })

@login_required
@require_POST
def update_shift_time(request):
    user = request.user
    data = json.loads(request.body)
    shift_date_str = data.get('shiftDate')
    time_type = data.get('timeType') # 'start' or 'end'
    new_time_str = data.get('newTime')

    shift = get_object_or_404(Shift, user=user, date=yyyymmdd_to_date(shift_date_str))

    try:
        new_time = datetime.strptime(new_time_str, '%H:%M').time()
    except ValueError:
        return JsonResponse({'status': 'error', 'message': 'Неверный формат времени.'}, status=400)

    if time_type == 'start':
        shift.start_time = new_time
    elif time_type == 'end':
        shift.end_time = new_time
    else:
        return JsonResponse({'status': 'error', 'message': 'Неверный тип времени.'}, status=400)
    
    settings = get_user_settings(user)
    shift.worked_hours, shift.overtime_hours, shift.total_actual_hours = calculate_worked_hours(
        shift.start_time, shift.end_time, settings.break_duration, shift.get_pauses()
    )
    shift.earnings = calculate_shift_earnings(
        shift.worked_hours, shift.get_orders(), settings, user.tariffs.all()
    )
    shift.save()

    current_shift_data = get_shift_data_for_display(shift, settings)

    return JsonResponse({
        'status': 'success',
        'message': 'Время обновлено.',
        'shift_data': current_shift_data
    })

# --- API Endpoints for Settings Management ---

@login_required
@require_GET
def get_settings(request):
    user = request.user
    settings = get_user_settings(user)
    tariffs = user.tariffs.all().order_by('id')

    return JsonResponse({
        'hourlyRate': float(settings.hourly_rate),
        'breakDuration': float(settings.break_duration),
        'darkMode': settings.dark_mode,
        'rates': [
            {'id': tariff.id, 'label': tariff.label, 'rate': float(tariff.rate), 'countInTotal': tariff.count_in_total, 'applyPerOrder': tariff.apply_per_order}
            for tariff in tariffs
        ]
    })

@login_required
@require_POST
def save_settings(request):
    user = request.user
    data = json.loads(request.body)
    
    settings = get_user_settings(user)
    settings.hourly_rate = data.get('hourlyRate', settings.hourly_rate)
    settings.break_duration = data.get('breakDuration', settings.break_duration)
    settings.dark_mode = data.get('darkMode', settings.dark_mode)
    settings.save()

    # Update or create tariffs
    existing_tariff_ids = set(t.id for t in user.tariffs.all())
    updated_tariff_ids = set()

    for tariff_data in data.get('rates', []):
        tariff_id = tariff_data.get('id')
        if tariff_id:
            try:
                tariff = Tariff.objects.get(id=tariff_id, user=user)
                tariff.label = tariff_data.get('label', tariff.label)
                tariff.rate = tariff_data.get('rate', tariff.rate)
                tariff.count_in_total = tariff_data.get('countInTotal', tariff.count_in_total)
                tariff.apply_per_order = tariff_data.get('applyPerOrder', tariff.apply_per_order)
                tariff.save()
                updated_tariff_ids.add(tariff.id)
            except Tariff.DoesNotExist:
                # This could happen if a new tariff is added in the UI with a temporary ID
                # or if an ID is manipulated. For new tariffs, we expect no ID.
                pass
        
        # Create new tariff if no ID or not found
        if not tariff_id or tariff_id not in updated_tariff_ids:
            Tariff.objects.create(
                user=user,
                label=tariff_data.get('label'),
                rate=tariff_data.get('rate'),
                count_in_total=tariff_data.get('countInTotal'),
                apply_per_order=tariff_data.get('applyPerOrder')
            )
            
    # Delete tariffs that were not in the updated list
    for tariff_id in existing_tariff_ids - updated_tariff_ids:
        Tariff.objects.filter(id=tariff_id, user=user).delete()

    return JsonResponse({'status': 'success', 'message': 'Настройки сохранены!'})

@login_required
@require_POST
def toggle_dark_mode(request):
    user = request.user
    data = json.loads(request.body)
    dark_mode = data.get('darkMode', False)
    
    settings = get_user_settings(user)
    settings.dark_mode = dark_mode
    settings.save()
    
    return JsonResponse({'status': 'success', 'message': 'Тема обновлена.'})


# --- API Endpoints for Calendar ---

@login_required
@require_GET
def get_calendar_data(request):
    user = request.user
    year = int(request.GET.get('year'))
    month = int(request.GET.get('month')) # 0-indexed for JS, so 0-11
    
    start_date = date(year, month + 1, 1)
    end_date = date(year, month + 2, 1) - timedelta(days=1)

    shifts_in_month = Shift.objects.filter(
        user=user,
        date__gte=start_date,
        date__lte=end_date
    ).values_list('date', flat=True) # Only need dates to mark them

    # Convert dates to YYYY-MM-DD strings
    shift_dates_str = [d.strftime('%Y-%m-%d') for d in shifts_in_month]

    return JsonResponse({
        'shiftDatesWithData': shift_dates_str
    })

@login_required
@require_GET
def get_shift_details(request):
    user = request.user
    date_str = request.GET.get('date')
    shift_date = yyyymmdd_to_date(date_str)

    try:
        shift = Shift.objects.get(user=user, date=shift_date)
        settings = get_user_settings(user)
        shift_data = get_shift_data_for_display(shift, settings)
        return JsonResponse({'status': 'success', 'shift_data': shift_data})
    except Shift.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Смена не найдена.'}, status=404)

@login_required
@require_POST
def delete_shift(request):
    user = request.user
    data = json.loads(request.body)
    date_str = data.get('date')
    shift_date = yyyymmdd_to_date(date_str)

    try:
        shift = Shift.objects.get(user=user, date=shift_date)
        shift.delete()
        return JsonResponse({'status': 'success', 'message': 'Смена удалена.'})
    except Shift.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Смена не найдена.'}, status=404)

@login_required
@require_POST
def save_edited_shift(request):
    user = request.user
    data = json.loads(request.body)
    
    shift_date_str = data.get('date')
    shift_date = yyyymmdd_to_date(shift_date_str)
    
    shift = get_object_or_404(Shift, user=user, date=shift_date)

    # Update times
    start_time_str = data.get('startTime')
    end_time_str = data.get('endTime')
    shift.start_time = datetime.strptime(start_time_str, '%H:%M').time() if start_time_str and start_time_str != '--:--' else None
    shift.end_time = datetime.strptime(end_time_str, '%H:%M').time() if end_time_str and end_time_str != '--:--' else None

    # Update pauses and orders
    shift.set_pauses(data.get('pauses', []))
    shift.set_orders(data.get('orders', {}))

    # Recalculate everything
    settings = get_user_settings(user)
    shift.worked_hours, shift.overtime_hours, shift.total_actual_hours = calculate_worked_hours(
        shift.start_time, shift.end_time, settings.break_duration, shift.get_pauses()
    )
    shift.earnings = calculate_shift_earnings(
        shift.worked_hours, shift.get_orders(), settings, user.tariffs.all()
    )
    shift.save()
    
    return JsonResponse({'status': 'success', 'message': 'Смена успешно обновлена.'})


# --- API Endpoints for Statistics ---

@login_required
@require_GET
def get_stats(request):
    user = request.user
    period = request.GET.get('period') # 'week', 'month', 'custom'
    from_date_str = request.GET.get('fromDate')
    to_date_str = request.GET.get('toDate')

    today = timezone.localdate()
    fromDate = None
    toDate = None

    if period == 'week':
        # Monday as the start of the week
        fromDate = today - timedelta(days=today.weekday())
        toDate = fromDate + timedelta(days=6)
    elif period == 'month':
        fromDate = date(today.year, today.month, 1)
        toDate = date(today.year, today.month, 1) + timedelta(days=32)
        toDate = date(toDate.year, toDate.month, 1) - timedelta(days=1)
    elif period == 'custom':
        fromDate = yyyymmdd_to_date(from_date_str)
        toDate = yyyymmdd_to_date(to_date_str)
    else:
        return JsonResponse({'status': 'error', 'message': 'Неверный период.'}, status=400)

    if not fromDate or not toDate or fromDate > toDate:
        return JsonResponse({'status': 'error', 'message': 'Неверный диапазон дат.'}, status=400)

    stats_data = calculate_stats_for_range(user, fromDate, toDate)

    return JsonResponse({'status': 'success', 'stats': stats_data})

# --- Data Export ---

@login_required
@require_GET
def export_data(request):
    user = request.user
    
    try:
        response = generate_excel_export(user)
        return response
    except Exception as e:
        print(f"Export error: {e}")
        return JsonResponse({'status': 'error', 'message': 'Ошибка при экспорте данных.'}, status=500)