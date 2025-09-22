from datetime import timedelta, time, datetime, date
from django.utils import timezone
from django.http import HttpResponse
import json
import xlsxwriter
import io
from datetime import datetime

# --- General Utility Functions ---
def format_time(time_obj):
    if isinstance(time_obj, time):
        return time_obj.strftime('%H:%M')
    return time_obj # Return as is if not a time object (e.g., '--:--')

def get_current_date_string():
    return timezone.localdate().strftime('%d %B %Y, %A')

def date_to_yyyymmdd(date_obj):
    return date_obj.strftime('%Y-%m-%d')

def yyyymmdd_to_date(date_str):
    return datetime.strptime(date_str, '%Y-%m-%d').date()

# --- Shift Calculation Functions ---
def time_to_minutes(time_str):
    if not time_str: return 0
    try:
        hours, minutes = map(int, time_str.split(':'))
        return hours * 60 + minutes
    except ValueError:
        return 0

def calculate_worked_hours(start_time_obj, end_time_obj, break_duration, pauses_list):
    if not start_time_obj or not end_time_obj:
        return 0.00, 0.00, 0.00

    start_minutes = time_to_minutes(format_time(start_time_obj))
    end_minutes = time_to_minutes(format_time(end_time_obj))

    # Handle shifts spanning midnight
    if end_minutes < start_minutes:
        end_minutes += 24 * 60

    total_shift_minutes = end_minutes - start_minutes

    pause_minutes = 0
    for pause in pauses_list:
        if pause.get('start') and pause.get('end'):
            p_start = time_to_minutes(pause['start'])
            p_end = time_to_minutes(pause['end'])
            if p_end < p_start: # Pause also spans midnight
                p_end += 24 * 60
            pause_minutes += (p_end - p_start)

    total_minutes_net = total_shift_minutes - pause_minutes
    
    gross_hours = total_minutes_net / 60
    
    # Apply break if shift is longer than 4 hours
    net_hours = gross_hours
    if gross_hours > 4:
        net_hours = max(0.0, gross_hours - float(break_duration))

    paid_hours = min(net_hours, 12.0)
    overtime_hours = max(0.0, net_hours - 12.0)

    return round(paid_hours, 2), round(overtime_hours, 2), round(net_hours, 2)

def calculate_shift_earnings(worked_hours, orders_dict, settings, tariffs_queryset):
    hourly_earnings = float(worked_hours) * float(settings.hourly_rate)
    
    order_earnings = 0.0
    for tariff in tariffs_queryset:
        count = orders_dict.get(str(tariff.id), 0)
        order_earnings += float(count) * float(tariff.rate)
    
    return round(hourly_earnings + order_earnings, 2)


# tracker/utils.py

def get_shift_data_for_display(shift, settings, is_paused=None):
    """
    Prepares shift data for display on the frontend, including calculated fields.
    """
    from .models import Tariff # Import here to avoid circular dependency

    if not shift or not shift.start_time:
        # Если смены нет или она не начата, возвращаем пустые данные
        return {
            'date': date_to_yyyymmdd(timezone.localdate()),
            'startTime': '--:--',
            'endTime': '--:--',
            'isPaused': False,
            'pauses': [],
            'orders': {},
            'workedHoursPaid': 0.00,
            'overtimeHours': 0.00,
            'totalActualHours': 0.00,
            'totalOrdersCount': 0,
            'earnings': 0.00,
        }
    
    
    # Определяем текущий статус паузы, если он не передан явно
    pauses = shift.get_pauses()
    if is_paused is None:
        is_paused = bool(pauses and pauses[-1].get('end') is None)

    # Определяем временную "конечную точку" для расчетов
    effective_end_time = shift.end_time
    if not effective_end_time: # Если смена активна
        if is_paused:
            # Если на паузе, считаем время до начала паузы
            last_pause_start = pauses[-1]['start']
            effective_end_time = datetime.strptime(last_pause_start, '%H:%M').time()
        else:
            # Если не на паузе, считаем до текущего момента
            effective_end_time = timezone.localtime().time()
    
    # Пересчитываем все показатели на основе актуальных данных
    worked_hours_paid, overtime_hours, total_actual_hours = calculate_worked_hours(
        shift.start_time, effective_end_time, settings.break_duration, pauses
    )
    
    
    user_tariffs = Tariff.objects.filter(user=shift.user)
    
    earnings = calculate_shift_earnings(
        worked_hours_paid, shift.get_orders(), settings, user_tariffs
    )

    total_orders_count = sum(
        shift.get_orders().get(str(tariff.id), 0)
        for tariff in user_tariffs if tariff.count_in_total
    )

    return {
        'date': date_to_yyyymmdd(shift.date),
        'startTime': format_time(shift.start_time),
        'endTime': format_time(shift.end_time) if shift.end_time else '--:--',
        'isPaused': is_paused,
        'pauses': pauses,
        'orders': shift.get_orders(),
        'workedHoursPaid': round(worked_hours_paid, 2),
        'overtimeHours': round(overtime_hours, 2),
        'totalActualHours': round(total_actual_hours, 2),
        'totalOrdersCount': total_orders_count,
        'earnings': round(earnings, 2),
    }

# --- Stats Calculation Functions ---

def calculate_stats_for_range(user, fromDate, toDate):
    """
    Calculates aggregated statistics for a given date range.
    Includes comparison with the previous equivalent period.
    """
    from .models import Shift, Tariff # Локальный импорт для избежания циклических зависимостей

    def aggregate_shifts(shifts, user_for_tariffs):
        if not shifts:
            return {
                'workedDays': 0, 'totalOrders': 0, 'totalHours': 0.0,
                'totalEarnings': 0.0, 'bestDay': None
            }
        
        total_earnings = sum(s.earnings for s in shifts)
        total_hours = sum(s.worked_hours for s in shifts)
        
        # --- НАЧАЛО ИСПРАВЛЕНИЯ ---

        # Получаем ID только тех тарифов, которые должны учитываться в общем количестве
        counted_tariff_ids = set(
            str(t.id) for t in Tariff.objects.filter(user=user_for_tariffs, count_in_total=True)
        )

        # Собираем все заказы из всех смен в один словарь
        all_orders = {}
        for shift in shifts:
            shift_orders = shift.get_orders()
            for tariff_id, count in shift_orders.items():
                all_orders[tariff_id] = all_orders.get(tariff_id, 0) + count
        
        # Суммируем количество заказов только по "учитываемым" тарифам
        total_orders_count = sum(
            count for tariff_id, count in all_orders.items() if tariff_id in counted_tariff_ids
        )
        
        # --- КОНЕЦ ИСПРАВЛЕНИЯ ---

        best_day_shift = max(shifts, key=lambda s: s.earnings)
        
        # Считаем заказы для лучшего дня, также с учетом флага count_in_total
        best_day_orders_count = sum(
            count for tariff_id, count in best_day_shift.get_orders().items() if tariff_id in counted_tariff_ids
        )

        return {
            'workedDays': len(shifts),
            'totalOrders': total_orders_count,
            'totalHours': round(float(total_hours), 2),
            'totalEarnings': round(float(total_earnings), 2),
            'bestDay': {
                'date': date_to_yyyymmdd(best_day_shift.date),
                'earnings': round(float(best_day_shift.earnings), 2),
                'workedHours': round(float(best_day_shift.worked_hours), 2),
                'totalOrders': best_day_orders_count
            } if best_day_shift else None
        }

    # Текущий период
    current_shifts = list(Shift.objects.filter(
        user=user,
        date__gte=fromDate,
        date__lte=toDate
    ))
    current_stats = aggregate_shifts(current_shifts, user)

    # Предыдущий период
    duration_days = (toDate - fromDate).days + 1
    prev_to_date = fromDate - timedelta(days=1)
    prev_from_date = prev_to_date - timedelta(days=duration_days - 1)

    previous_shifts = list(Shift.objects.filter(
        user=user,
        date__gte=prev_from_date,
        date__lte=prev_to_date
    ))
    previous_stats = aggregate_shifts(previous_shifts, user)

    return {
        'current': current_stats,
        'previous': previous_stats
    }


# --- Excel Export Function ---
def generate_excel_export(user):
    """
    Generates an in-memory Excel file of the user's shift data.
    """
    from .models import Shift, Tariff # Локальный импорт для избежания циклических зависимостей

    output = io.BytesIO()
    # Создаем Excel-файл в памяти
    workbook = xlsxwriter.Workbook(output, {'in_memory': True})
    worksheet = workbook.add_worksheet('Смены')

    # Определяем форматы для ячеек
    bold = workbook.add_format({'bold': True})
    date_format = workbook.add_format({'num_format': 'yyyy-mm-dd'})
    time_format = workbook.add_format({'num_format': 'hh:mm'})
    money_format = workbook.add_format({'num_format': '#,##0.00 "₽"'})

    # Получаем все тарифы пользователя для создания динамических колонок
    user_tariffs = Tariff.objects.filter(user=user).order_by('id')
    tariff_labels = [t.label for t in user_tariffs]

    # Определяем заголовки
    headers = [
        'Дата', 'Начало', 'Конец', 'Оплачиваемые часы', 'Сверхурочные часы',
        'Общее кол-во заказов', 'Заработок',
    ] + tariff_labels  # Добавляем названия тарифов в заголовки

    # Записываем заголовки в первую строку
    for col_num, header in enumerate(headers):
        worksheet.write(0, col_num, header, bold)

    # Получаем все смены пользователя
    shifts = Shift.objects.filter(user=user).order_by('date')
    row_num = 1

    for shift in shifts:
        orders = shift.get_orders()
        total_orders = sum(orders.values())

        # Записываем данные смены в строку
        worksheet.write_date(row_num, 0, shift.date, date_format)
        # Для времени используем write_datetime, чтобы сохранить формат времени
        if shift.start_time:
            worksheet.write_datetime(row_num, 1, datetime.combine(shift.date, shift.start_time), time_format)
        if shift.end_time:
            worksheet.write_datetime(row_num, 2, datetime.combine(shift.date, shift.end_time), time_format)

        worksheet.write_number(row_num, 3, shift.worked_hours or 0)
        worksheet.write_number(row_num, 4, shift.overtime_hours or 0)
        worksheet.write_number(row_num, 5, total_orders)
        worksheet.write_number(row_num, 6, shift.earnings or 0, money_format)

        # Записываем количество заказов для каждого тарифа
        for i, tariff in enumerate(user_tariffs):
            order_count = orders.get(str(tariff.id), 0)
            worksheet.write_number(row_num, 7 + i, order_count)

        row_num += 1

    # Настраиваем ширину колонок для лучшей читаемости
    worksheet.set_column('A:A', 12)
    worksheet.set_column('B:C', 10)
    worksheet.set_column('D:G', 20)
    
    workbook.close()
    output.seek(0) # Перемещаем курсор в начало файла

    # Создаем HTTP-ответ с файлом
    response = HttpResponse(
        output.read(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    )
    response['Content-Disposition'] = f'attachment; filename="work_report_{user.username}.xlsx"'
    return response