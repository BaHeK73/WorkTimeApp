// tracker/static/tracker/js/app.js (ПОЛНАЯ ОБНОВЛЕННАЯ ВЕРСИЯ)

document.addEventListener('DOMContentLoaded', () => {
    // --- ГЛОБАЛЬНЫЕ ПЕРЕМЕННЫЕ ---
    let settings = {};
    let shiftData = {};
    let activeTimer = null;
    let shiftDatesWithData = []; // Для календаря
    let currentCalendarDate = new Date();

    // --- DOM-элементы ---
    const startShiftBtn = document.getElementById('start-shift-btn');
    const pauseShiftBtn = document.getElementById('pause-shift-btn');
    const endShiftBtn = document.getElementById('end-shift-btn');
    const editShiftBtn = document.getElementById('edit-shift-btn');

    // --- Общение с API ---
    async function apiFetch(url, options = {}) {
        showLoading(true);
        try {
            const defaultOptions = {
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': CSRF_TOKEN,
                },
            };
            const mergedOptions = { ...defaultOptions, ...options };
            if (mergedOptions.body) {
                mergedOptions.body = JSON.stringify(mergedOptions.body);
            }

            const response = await fetch(url, mergedOptions);

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.message || `Ошибка сервера: ${response.status}`);
            }
            
            if (response.headers.get("content-type")?.includes("application/json")) {
                 return await response.json();
            }
            return response;

        } catch (error) {
            console.error('Ошибка API:', error);
            showToast(error.message, 'error');
            throw error;
        } finally {
            showLoading(false);
        }
    }

    // --- ИНИЦИАЛИЗАЦИЯ ПРИЛОЖЕНИЯ ---
    function initializeApp() {
        const settingsElement = document.getElementById('initial-settings');
        const shiftElement = document.getElementById('initial-shift');
        
        if (settingsElement) settings = JSON.parse(settingsElement.textContent);
        if (shiftElement) shiftData = JSON.parse(shiftElement.textContent);
        
        applyTheme();
        updateDisplay();
        renderOrders();
        setupEventListeners();
        generateCalendar(new Date().getFullYear(), new Date().getMonth());
        fetchAndRenderStats('week'); // Загружаем статистику по умолчанию
    }

    // --- ОБНОВЛЕНИЕ ИНТЕРФЕЙСА ---
    function updateDisplay() {
        const isToday = shiftData.date === new Date().toISOString().split('T')[0];

        document.getElementById('current-date').textContent = new Date(shiftData.date.replace(/-/g, '/')).toLocaleDateString('ru-RU', {
            day: 'numeric', month: 'long', year: 'numeric', weekday: 'long'
        });
        document.getElementById('start-time').textContent = shiftData.startTime || '--:--';
        document.getElementById('end-time').textContent = shiftData.endTime || '--:--';
        document.getElementById('worked-hours').textContent = (shiftData.workedHoursPaid || 0).toFixed(2);
        document.getElementById('overtime-hours').textContent = (shiftData.overtimeHours || 0).toFixed(2);
        document.getElementById('total-orders').textContent = shiftData.totalOrdersCount || 0;
        document.getElementById('earnings').textContent = (shiftData.earnings || 0).toFixed(2);

        updateButtonStates(isToday);
        updateLiveMetrics();
    }

    function renderOrders() {
        const container = document.getElementById('orders-container');
        container.innerHTML = '';
        settings.rates.forEach(rate => {
            const orderCount = shiftData.orders ? (shiftData.orders[rate.id] || 0) : 0;
            const div = document.createElement('div');
            div.className = 'order-item';
            div.innerHTML = `
                <span>${rate.label} (${rate.rate}₽)</span>
                <div class="order-controls">
                    <button class="order-btn" data-action="remove" data-id="${rate.id}">-</button>
                    <span class="order-count">${orderCount}</span>
                    <button class="order-btn" data-action="add" data-id="${rate.id}">+</button>
                </div>
            `;
            container.appendChild(div);
        });
    }
    

    function updateButtonStates(isToday) {
        const isShiftStarted = shiftData.startTime && shiftData.startTime !== '--:--';
        const isShiftEnded = shiftData.endTime && shiftData.endTime !== '--:--';

        // --- ЛОГИКА ДЛЯ КНОПОК УПРАВЛЕНИЯ СМЕНОЙ ---
        // Эти кнопки должны быть видны только для сегодняшней смены
        startShiftBtn.classList.toggle('hidden', !isToday);
        pauseShiftBtn.classList.toggle('hidden', !isToday);
        endShiftBtn.classList.toggle('hidden', !isToday);

        // Обновляем текст и состояние кнопок, если они видимы
        if (isToday) {
            startShiftBtn.textContent = isShiftStarted ? 'Сбросить смену' : 'Начать смену';
            pauseShiftBtn.textContent = shiftData.isPaused ? 'Продолжить' : 'Пауза';

            pauseShiftBtn.disabled = !isShiftStarted || isShiftEnded;
            endShiftBtn.disabled = !isShiftStarted || isShiftEnded;
        }

        // --- ИСПРАВЛЕННАЯ ЛОГИКА ДЛЯ КНОПКИ РЕДАКТИРОВАНИЯ ---
        // Кнопка "Редактировать" должна быть видна, если:
        // 1. Это НЕ сегодняшний день (isToday === false)
        // 2. И для этого дня есть начатая смена (isShiftStarted === true)
        const showEditButton = !isToday && isShiftStarted;
        editShiftBtn.classList.toggle('hidden', !showEditButton);


        // Блокируем/разблокируем кнопки заказов
        document.querySelectorAll('.order-btn').forEach(btn => {
            // Заказы можно менять, только если смена не завершена (неважно, сегодня или в режиме редактирования)
            btn.disabled = isShiftEnded;
        });
    }

    function updateLiveMetrics() {
        clearInterval(activeTimer);
        document.getElementById('current-time').textContent = '--:--:--';

        if (shiftData.startTime && shiftData.startTime !== '--:--' && shiftData.endTime === '--:--' && !shiftData.isPaused) {
            const [startHours, startMinutes] = shiftData.startTime.split(':').map(Number);
            const startDate = new Date(shiftData.date.replace(/-/g, '/'));
            startDate.setHours(startHours, startMinutes, 0, 0);

            let totalPauseMs = 0;
            shiftData.pauses.forEach(p => {
                if (p.start && p.end) {
                    const [psh, psm] = p.start.split(':').map(Number);
                    const [peh, pem] = p.end.split(':').map(Number);
                    const pStartDate = new Date(startDate);
                    pStartDate.setHours(psh, psm, 0, 0);
                    const pEndDate = new Date(startDate);
                    pEndDate.setHours(peh, pem, 0, 0);
                    totalPauseMs += (pEndDate - pStartDate);
                }
            });

            activeTimer = setInterval(() => {
                const now = new Date();
                document.getElementById('current-time').textContent = now.toLocaleTimeString('ru-RU');
                const totalElapsedMs = now - startDate;
                const netElapsedMs = totalElapsedMs - totalPauseMs;
                let grossHours = netElapsedMs / (1000 * 60 * 60);
                if (grossHours < 0) grossHours = 0;
                let netHours = grossHours;
                if (grossHours > 4) netHours -= settings.breakDuration;
                if (netHours < 0) netHours = 0;
                let orderEarnings = 0;
                settings.rates.forEach(rate => {
                    const count = shiftData.orders[rate.id] || 0;
                    orderEarnings += count * rate.rate;
                });
                const hourlyEarnings = netHours * settings.hourlyRate;
                const totalEarnings = hourlyEarnings + orderEarnings;
                document.getElementById('worked-hours').textContent = netHours.toFixed(2);
                document.getElementById('earnings').textContent = totalEarnings.toFixed(2);
            }, 1000);
        }
    }

    // --- ОБРАБОТЧИКИ СОБЫТИЙ ---
    function setupEventListeners() {
        // Управление сменой
        startShiftBtn.addEventListener('click', handleStartShift);
        pauseShiftBtn.addEventListener('click', handlePauseToggle);
        endShiftBtn.addEventListener('click', handleEndShift);
        editShiftBtn.addEventListener('click', openEditModal);
        document.getElementById('orders-container').addEventListener('click', handleOrderUpdate);

        // Модальные окна настроек
        document.getElementById('settings-btn').addEventListener('click', openSettingsModal);
        document.getElementById('settings-modal').querySelector('.close-button').addEventListener('click', () => document.getElementById('settings-modal').style.display = 'none');
        document.getElementById('settings-form').addEventListener('submit', handleSaveSettings);
        document.getElementById('add-rate-btn').addEventListener('click', () => addRateRow());
        document.getElementById('rates-table-body').addEventListener('click', handleRateDelete);

        // Модальное окно редактирования
        document.getElementById('edit-shift-modal').querySelector('.close-button').addEventListener('click', () => document.getElementById('edit-shift-modal').style.display = 'none');
        document.getElementById('edit-shift-form').addEventListener('submit', handleSaveEditedShift);
        document.getElementById('delete-shift-btn').addEventListener('click', handleDeleteShift);
        document.getElementById('add-pause-btn').addEventListener('click', addEditPauseRow);
        document.getElementById('edit-pauses-container').addEventListener('click', (e) => { if(e.target.classList.contains('delete-pause-btn')) e.target.closest('.pause-row').remove() });

        // Общее
        document.getElementById('theme-toggle').addEventListener('click', handleThemeToggle);
        document.getElementById('export-btn').addEventListener('click', handleExport);
        document.querySelector('.tabs').addEventListener('click', handleTabSwitch);

        // Календарь
        document.getElementById('prev-month').addEventListener('click', () => changeMonth(-1));
        document.getElementById('next-month').addEventListener('click', () => changeMonth(1));
        document.getElementById('calendar-body').addEventListener('click', handleDateClick);

        // Статистика
        document.getElementById('stats-period').addEventListener('change', handleStatsPeriodChange);
        document.getElementById('apply-dates-btn').addEventListener('click', handleApplyCustomDates);
    }

    // --- Функции-обработчики (управление сменой) ---
    async function handleStartShift() {
        if (shiftData.startTime !== '--:--' && !confirm('Вы уверены, что хотите сбросить текущую смену?')) return;
        try {
            const response = await apiFetch('/api/shift/start/', { method: 'POST', body: { force_reset: true } });
            shiftData = response.shift_data;
            updateDisplay();
            renderOrders();
            showToast(response.message, 'success');
            await generateCalendar(currentCalendarDate.getFullYear(), currentCalendarDate.getMonth());
        } catch (error) {}
    }

    async function handlePauseToggle() {
        try {
            const response = await apiFetch('/api/shift/pause/', { method: 'POST' });
            shiftData = response.shift_data;
            updateDisplay();
            showToast(response.message, 'info');
        } catch (error) {}
    }

    async function handleEndShift() {
        if (!confirm('Вы уверены, что хотите завершить смену?')) return;
        try {
            const response = await apiFetch('/api/shift/end/', { method: 'POST' });
            shiftData = response.shift_data;
            updateDisplay();
            showToast(response.message, 'success');
            await generateCalendar(currentCalendarDate.getFullYear(), currentCalendarDate.getMonth());
        } catch (error) {}
    }
    
    async function handleOrderUpdate(e) {
        if (!e.target.classList.contains('order-btn')) return;
        const tariffId = e.target.dataset.id;
        const action = e.target.dataset.action;
        try {
            const response = await apiFetch('/api/shift/update-order/', {
                method: 'POST',
                body: { tariffId: parseInt(tariffId), action: action, shiftDate: shiftData.date }
            });
            shiftData = response.shift_data;
            updateDisplay();
            renderOrders();
        } catch (error) {}
    }

    // --- Функции-обработчики (редактирование смены) ---
    function openEditModal() {
        document.getElementById('edit-shift-date').value = shiftData.date;
        document.getElementById('edit-modal-title').textContent = `Редактировать смену за ${shiftData.date}`;
        document.getElementById('edit-start-time').value = shiftData.startTime !== '--:--' ? shiftData.startTime : '';
        document.getElementById('edit-end-time').value = shiftData.endTime !== '--:--' ? shiftData.endTime : '';
        
        // Рендер пауз
        const pausesContainer = document.getElementById('edit-pauses-container');
        pausesContainer.innerHTML = '';
        shiftData.pauses.forEach(pause => addEditPauseRow(pause));

        // Рендер заказов
        const ordersContainer = document.getElementById('edit-orders-container');
        ordersContainer.innerHTML = '';
        settings.rates.forEach(rate => {
            const count = shiftData.orders[rate.id] || 0;
            const div = document.createElement('div');
            div.className = 'form-group order-edit-row';
            div.innerHTML = `
                <label>${rate.label}</label>
                <input type="number" class="edit-order-count" data-id="${rate.id}" value="${count}" min="0">
            `;
            ordersContainer.appendChild(div);
        });

        document.getElementById('edit-shift-modal').style.display = 'block';
    }

    function addEditPauseRow(pause = {start: '', end: ''}) {
        const container = document.getElementById('edit-pauses-container');
        const div = document.createElement('div');
        div.className = 'pause-row';
        div.innerHTML = `
            <input type="time" class="edit-pause-start" value="${pause.start || ''}">
            <span>-</span>
            <input type="time" class="edit-pause-end" value="${pause.end || ''}">
            <button type="button" class="delete-pause-btn">🗑️</button>
        `;
        container.appendChild(div);
    }
    
    async function handleSaveEditedShift(e) {
        e.preventDefault();
        const editedShift = {
            date: document.getElementById('edit-shift-date').value,
            startTime: document.getElementById('edit-start-time').value,
            endTime: document.getElementById('edit-end-time').value,
            pauses: [],
            orders: {}
        };

        document.querySelectorAll('.pause-row').forEach(row => {
            const start = row.querySelector('.edit-pause-start').value;
            const end = row.querySelector('.edit-pause-end').value;
            if (start && end) {
                editedShift.pauses.push({ start, end });
            }
        });

        document.querySelectorAll('.edit-order-count').forEach(input => {
            editedShift.orders[input.dataset.id] = parseInt(input.value) || 0;
        });

        try {
            const response = await apiFetch('/api/shift/save-edited/', { method: 'POST', body: editedShift });
            
            // Запрашиваем обновленные данные для этой даты
            const updatedShiftResponse = await apiFetch(`/api/shift/details/?date=${editedShift.date}`);
            shiftData = updatedShiftResponse.shift_data;

            updateDisplay();
            renderOrders();
            document.getElementById('edit-shift-modal').style.display = 'none';
            showToast(response.message, 'success');
            await generateCalendar(currentCalendarDate.getFullYear(), currentCalendarDate.getMonth()); // Обновить календарь
        } catch(error) {}
    }

    async function handleDeleteShift() {
        const dateToDelete = document.getElementById('edit-shift-date').value;
        if (!confirm(`Вы уверены, что хотите удалить смену за ${dateToDelete}? Это действие необратимо.`)) return;

        try {
            const response = await apiFetch('/api/shift/delete/', { method: 'POST', body: { date: dateToDelete } });
            
            // Сбрасываем интерфейс на сегодняшний день
            const todayShiftResponse = await apiFetch(`/api/shift/details/?date=${new Date().toISOString().split('T')[0]}`);
            shiftData = todayShiftResponse.shift_data;

            updateDisplay();
            renderOrders();
            document.getElementById('edit-shift-modal').style.display = 'none';
            showToast(response.message, 'success');
            await generateCalendar(currentCalendarDate.getFullYear(), currentCalendarDate.getMonth());
        } catch(error) {}
    }

    // --- Функции-обработчики (настройки) ---
    function openSettingsModal() {
        document.getElementById('hourly-rate').value = settings.hourlyRate;
        document.getElementById('break-duration').value = settings.breakDuration;
        const ratesBody = document.getElementById('rates-table-body');
        ratesBody.innerHTML = '';
        settings.rates.forEach(rate => addRateRow(rate));
        document.getElementById('settings-modal').style.display = 'block';
    }
    function addRateRow(rate = {}) {
        const ratesBody = document.getElementById('rates-table-body');
        const newRow = ratesBody.insertRow();
        if (rate.id) newRow.dataset.id = rate.id;
        newRow.innerHTML = `<td><input type="text" value="${rate.label || ''}" required></td><td><input type="number" step="0.01" value="${rate.rate || 0}" required></td><td><input type="checkbox" ${rate.countInTotal ? 'checked' : ''}></td><td><input type="checkbox" ${rate.applyPerOrder ? 'checked' : ''}></td><td><button class="delete-rate-btn">🗑️</button></td>`;
    }
    function handleRateDelete(e) { if (e.target.classList.contains('delete-rate-btn')) e.target.closest('tr').remove(); }
    async function handleSaveSettings(e) {
        e.preventDefault();
        const newSettings = { hourlyRate: parseFloat(document.getElementById('hourly-rate').value), breakDuration: parseFloat(document.getElementById('break-duration').value), darkMode: settings.darkMode, rates: [] };
        document.querySelectorAll('#rates-table-body tr').forEach(row => {
            newSettings.rates.push({ id: row.dataset.id ? parseInt(row.dataset.id) : null, label: row.cells[0].querySelector('input').value, rate: parseFloat(row.cells[1].querySelector('input').value), countInTotal: row.cells[2].querySelector('input').checked, applyPerOrder: row.cells[3].querySelector('input').checked });
        });
        try {
            const response = await apiFetch('/api/settings/save/', { method: 'POST', body: newSettings });
            const updatedSettings = await apiFetch('/api/settings/get/');
            settings = updatedSettings;
            showToast(response.message, 'success');
            document.getElementById('settings-modal').style.display = 'none';
            renderOrders();
        } catch (error) {}
    }

    // --- Функции-обработчики (календарь, статистика, общее) ---
    async function handleThemeToggle() {
        const isDark = document.body.classList.toggle('dark-mode');
        settings.darkMode = isDark;
        try { await apiFetch('/api/settings/toggle-dark-mode/', { method: 'POST', body: { darkMode: isDark } }); } catch (error) {}
    }
    async function handleExport() {
        showLoading(true);
        try {
            const response = await fetch('/export/');
            if (!response.ok) throw new Error('Ошибка экспорта');
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.style.display = 'none'; a.href = url;
            const disposition = response.headers.get('content-disposition');
            a.download = disposition ? disposition.split('filename=')[1].replace(/"/g, '') : 'report.xlsx';
            document.body.appendChild(a); a.click(); window.URL.revokeObjectURL(url);
            showToast('Экспорт успешно завершен!', 'success');
        } catch (error) { showToast(error.message, 'error');
        } finally { showLoading(false); }
    }
    function handleTabSwitch(e) {
        if (!e.target.classList.contains('tab-btn')) return;
        const targetPanelId = e.target.dataset.tab;
        document.querySelectorAll('.tab-btn').forEach(btn => btn.classList.remove('active'));
        document.querySelectorAll('.panel').forEach(panel => panel.classList.remove('active'));
        e.target.classList.add('active');
        document.getElementById(targetPanelId).classList.add('active');
    }
    async function generateCalendar(year, month) {
        currentCalendarDate.setFullYear(year, month);
        const monthName = currentCalendarDate.toLocaleDateString('ru-RU', { month: 'long' });
        document.getElementById('month-year').textContent = `${monthName.charAt(0).toUpperCase() + monthName.slice(1)} ${year}`;
        const calendarBody = document.getElementById('calendar-body');
        calendarBody.innerHTML = '';
        try {
            const data = await apiFetch(`/api/calendar/get-data/?year=${year}&month=${month}`);
            shiftDatesWithData = data.shiftDatesWithData;
        } catch (error) { shiftDatesWithData = []; }
        const firstDay = new Date(year, month, 1).getDay();
        const daysInMonth = new Date(year, month + 1, 0).getDate();
        let date = 1;
        for (let i = 0; i < 6; i++) {
            const row = document.createElement('tr');
            for (let j = 0; j < 7; j++) {
                if (i === 0 && j < (firstDay === 0 ? 6 : firstDay - 1)) {
                    row.appendChild(document.createElement('td'));
                } else if (date > daysInMonth) {
                    break;
                } else {
                    const cell = document.createElement('td');
                    cell.textContent = date;
                    const dateStr = `${year}-${String(month + 1).padStart(2, '0')}-${String(date).padStart(2, '0')}`;
                    cell.dataset.date = dateStr;
                    if (shiftDatesWithData.includes(dateStr)) cell.classList.add('has-data');
                    if (date === new Date().getDate() && year === new Date().getFullYear() && month === new Date().getMonth()) cell.classList.add('today');
                    row.appendChild(cell);
                    date++;
                }
            }
            calendarBody.appendChild(row);
        }
    }
    function changeMonth(delta) {
        currentCalendarDate.setMonth(currentCalendarDate.getMonth() + delta);
        generateCalendar(currentCalendarDate.getFullYear(), currentCalendarDate.getMonth());
    }
    async function handleDateClick(e) {
        if (e.target.tagName !== 'TD' || !e.target.dataset.date) return;
        const dateStr = e.target.dataset.date;
        document.querySelector('.tab-btn[data-tab="shift-panel"]').click(); // Переключаемся на вкладку "Смена"
        try {
            const response = await apiFetch(`/api/shift/details/?date=${dateStr}`);
            shiftData = response.shift_data;
            showToast(`Загружены данные за ${dateStr}`, 'info');
        } catch (error) {
            shiftData = { date: dateStr, startTime: '--:--', endTime: '--:--', isPaused: false, pauses: [], orders: {}, workedHoursPaid: 0, overtimeHours: 0, totalOrdersCount: 0, earnings: 0 };
            showToast(`Нет данных за ${dateStr}`, 'info');
        }
        updateDisplay();
        renderOrders();
    }
    function handleStatsPeriodChange(e) {
        const period = e.target.value;
        document.getElementById('custom-date-range').classList.toggle('hidden', period !== 'custom');
        if (period !== 'custom') {
            fetchAndRenderStats(period);
        }
    }
    function handleApplyCustomDates() {
        const fromDate = document.getElementById('from-date').value;
        const toDate = document.getElementById('to-date').value;
        if (fromDate && toDate) {
            fetchAndRenderStats('custom', fromDate, toDate);
        } else {
            showToast('Пожалуйста, выберите обе даты', 'error');
        }
    }
    async function fetchAndRenderStats(period, fromDate = null, toDate = null) {
        let url = `/api/stats/get/?period=${period}`;
        if (period === 'custom' && fromDate && toDate) {
            url += `&fromDate=${fromDate}&toDate=${toDate}`;
        }
        try {
            const response = await apiFetch(url);
            renderStats(response.stats);
        } catch (error) {}
    }
    function renderStats(stats) {
        const container = document.getElementById('stats-container');
        container.innerHTML = `
            <div class="stats-period-card">
                <h3>Текущий период</h3>
                <div class="stats-grid">
                    ${renderStatItem('Дней отработано', stats.current.workedDays, stats.previous.workedDays)}
                    ${renderStatItem('Всего заказов', stats.current.totalOrders, stats.previous.totalOrders)}
                    ${renderStatItem('Всего часов', stats.current.totalHours.toFixed(2), stats.previous.totalHours)}
                    ${renderStatItem('Общий заработок, ₽', stats.current.totalEarnings.toFixed(2), stats.previous.totalEarnings)}
                </div>
            </div>
        `;
    }
    function renderStatItem(label, currentValue, prevValue) {
        let comparisonHtml = '';
        if (prevValue !== null) {
            let diff = 0;
            if (prevValue > 0) {
                diff = ((currentValue - prevValue) / prevValue) * 100;
            } else if (currentValue > 0) {
                diff = 100; // Если раньше было 0, а сейчас > 0
            }
            const diffClass = diff >= 0 ? 'positive' : 'negative';
            const sign = diff >= 0 ? '+' : '';
            comparisonHtml = `<span class="comparison ${diffClass}">${sign}${diff.toFixed(1)}%</span>`;
        }
        return `
            <div class="stat-item">
                <label>${label}</label>
                <div class="value">${currentValue} ${comparisonHtml}</div>
            </div>
        `;
    }

    // --- Утилиты ---
    function applyTheme() { if (settings.darkMode) document.body.classList.add('dark-mode'); else document.body.classList.remove('dark-mode'); }
    function showLoading(isLoading) { document.getElementById('loader').style.display = isLoading ? 'block' : 'none'; }
    function showToast(message, type = 'info') {
        const toastContainer = document.getElementById('toast-container');
        const toast = document.createElement('div');
        toast.className = `toast toast-${type}`;
        toast.textContent = message;
        toastContainer.appendChild(toast);
        setTimeout(() => toast.remove(), 3000);
    }
    
    // --- ЗАПУСК ПРИЛОЖЕНИЯ ---
    initializeApp();
});