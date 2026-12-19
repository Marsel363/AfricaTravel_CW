(() => {

    'use strict';

    const $ = (s, p = document) => p.querySelector(s);

    const read = (key, fallback) => {
        try {
            return JSON.parse(localStorage.getItem(key)) ?? fallback;
        } catch {
            return fallback;
        }
    };

    const save = (key, value) => {
        try {
            localStorage.setItem(key, JSON.stringify(value));
        } catch { }
    };

    const csrf = () => document.cookie.split('; ').find(x => x.startsWith('csrftoken='))?.split('=')[1] || $('[name=csrfmiddlewaretoken]')?.value || '';

    async function api(url, body, signal) {

        const response = await fetch(url, {
            method: body ? 'POST' : 'GET',
            credentials: 'same-origin',
            headers: body ? { 'X-CSRFToken': csrf() } : {},
            body,
            signal
        });

        let data;
        try {
            data = await response.json();
        } catch {
            throw new Error('Сервер вернул неожиданный ответ. Обновите страницу и повторите.');
        }

        if (!response.ok) {
            const error = new Error(data.error || 'Проверьте введённые данные.');
            error.data = data;
            throw error;
        }

        return data;


    }

    const money = value => new Intl.NumberFormat('ru-RU').format(value) + ' ₽';

    let timer;

    function notice(message, error = false) {
        const n = $('#notice');
        n.textContent = message;
        n.className = 'alert notice ' + (error ? 'alert-danger' : 'alert-success');
        clearTimeout(timer);
        timer = setTimeout(() => n.classList.add('d-none'), 5000);
    }

    $('#theme-toggle')?.addEventListener('click', () => {
        const theme = document.documentElement.dataset.bsTheme === 'dark' ? 'light' : 'dark';
        document.documentElement.dataset.bsTheme = theme;
        try {
            localStorage.setItem('africa-theme', theme);
        } catch { }
    });

    document.addEventListener('click', async event => {

        const button = event.target.closest('[data-favorite]');

        if (button && !button.disabled) {
            button.disabled = true;
            try {
                const data = await api('/api/favorites/' + button.dataset.favorite + '/', new URLSearchParams({ active: button.getAttribute('aria-pressed') === 'true' ? '0' : '1' }));
                button.setAttribute('aria-pressed', String(data.active));
                button.textContent = data.active ? '♥' : '♡';
                document.querySelectorAll('[data-favorite-count]').forEach(n => n.textContent = data.count);
                notice(data.active ? 'Тур добавлен в избранное' : 'Тур удалён из избранного');
                if ($('#favorites-grid') && !data.active) {
                    button.closest('.tour-column').remove();
                    if (!$('#favorites-grid .tour-column'))
                        $('#favorites-grid').innerHTML = '<div class="col-12"><div class="card empty p-5"><h3>В избранном пока пусто</h3><p>Добавьте туры из каталога.</p></div></div>';
                }
            } catch (e) {
                notice(e.message, true);
            } finally {
                button.disabled = false;
            }
        }

        const cancel = event.target.closest('[data-cancel]');

        if (cancel && !cancel.disabled) {
            if (!confirm('Отменить эту заявку?'))
                return;
            cancel.disabled = true;
            try {
                const data = await api('/api/bookings/' + cancel.dataset.cancel + '/cancel/', new URLSearchParams({ confirm: '1' }));
                const badge = $('#status-' + cancel.dataset.cancel);
                badge.textContent = data.label;
                badge.className = 'badge bg-secondary-lt';
                const card = cancel.closest('[data-booking]');
                cancel.remove();
                $('[data-group="cancelled"] .row').prepend(card);
                notice('Заявка отменена');
            } catch (e) {
                notice(e.message, true);
                cancel.disabled = false;
            }
        }


    });

    const filters = $('#filters');

    if (filters) {

        const results = $('#tour-results');
        let controller, delay;

        const values = read('africa-filters', {});

        Object.entries(values).forEach(([key, value]) => {
            if (filters.elements.namedItem(key))
                filters.elements.namedItem(key).value = value;
        });

        const layout = value => {
            results.classList.toggle('catalog-list', value === 'list');
            document.querySelectorAll('[data-layout]').forEach(b => {
                b.classList.toggle('active', b.dataset.layout === value);
                b.setAttribute('aria-pressed', String(b.dataset.layout === value));
            });
            save('africa-layout', value);
        };

        layout(read('africa-layout', 'grid'));

        document.querySelectorAll('[data-layout]').forEach(b => b.addEventListener('click', () => layout(b.dataset.layout)));

        async function update() {

            controller?.abort();
            controller = new AbortController();
            const signal = controller.signal;

            const params = new URLSearchParams(new FormData(filters));
            save('africa-filters', Object.fromEntries(params));

            results.setAttribute('aria-busy', 'true');
            $('#filter-error').classList.add('d-none');

            try {
                const data = await api('/api/tours/?' + params, null, signal);
                results.innerHTML = data.html;
                $('#result-count').textContent = 'Найдено туров: ' + data.count;
            }
            catch (e) {
                if (e.name !== 'AbortError') {
                    const error = $('#filter-error');
                    error.textContent = e.message;
                    error.classList.remove('d-none');
                }
            }
            finally {
                if (!signal.aborted)
                    results.setAttribute('aria-busy', 'false');
            }


        }

        filters.addEventListener('submit', e => {
            e.preventDefault();
            clearTimeout(delay);
            update();
        });

        filters.addEventListener('input', () => {
            clearTimeout(delay);
            delay = setTimeout(update, 320);
        });

        filters.addEventListener('change', () => {
            clearTimeout(delay);
            update();
        });

        filters.addEventListener('reset', () => {
            clearTimeout(delay);
            setTimeout(update, 0);
        });

        update();


    }

    const tripDates = $('#trip-dates');
    if (tripDates) {
        const dates = [...tripDates.querySelectorAll('[name=departure]')];
        const byDate = new Map(dates.map(date => [date.value, date]));
        const dayGrid = $('[data-calendar-days]', tripDates);
        const monthTitle = $('[data-calendar-month]', tripDates);
        const selection = $('[data-calendar-selection]', tripDates);
        const prev = $('[data-month-step="-1"]', tripDates);
        const next = $('[data-month-step="1"]', tripDates);
        const firstMonth = dates[0].value.slice(0, 7);
        const lastMonth = dates.at(-1).value.slice(0, 7);
        const monthFormat = new Intl.DateTimeFormat('ru-RU', {
            month: 'long', year: 'numeric', timeZone: 'UTC'
        });
        const dayFormat = new Intl.DateTimeFormat('ru-RU', {
            day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC'
        });
        const initial = dates.find(date => date.checked) ?? dates.find(date => !date.disabled) ?? dates[0];
        let month = initial.value.slice(0, 7);
        let needsDate = Boolean($('#departure-warning'));

        function showSelection() {
            const selected = dates.find(date => date.checked);
            selection.hidden = false;
            if (!selected) {
                selection.textContent = dates.some(date => !date.disabled && date.value.startsWith(month))
                    ? 'Выберите день выезда.'
                    : 'В этом месяце нет свободных выездов.';
                return;
            }
            selection.textContent = selected.dataset.period +
                ' · ' + selected.dataset.seats;
            for (const button of dayGrid.querySelectorAll('button:not(:disabled)')) {
                button.setAttribute('aria-pressed', String(button.dataset.date === selected.value));
            }
        }

        function renderMonth() {
            const first = new Date(month + '-01T00:00:00Z');
            const year = first.getUTCFullYear();
            const monthIndex = first.getUTCMonth();
            const startOffset = (first.getUTCDay() + 6) % 7;
            const daysInMonth = new Date(Date.UTC(year, monthIndex + 1, 0)).getUTCDate();
            monthTitle.textContent = monthFormat.format(first);
            prev.disabled = month === firstMonth;
            next.disabled = month === lastMonth;
            dayGrid.replaceChildren();
            for (let i = 0; i < startOffset; i++) {
                const space = document.createElement('span');
                space.setAttribute('aria-hidden', 'true');
                dayGrid.append(space);
            }
            for (let day = 1; day <= daysInMonth; day++) {
                const key = month + '-' + String(day).padStart(2, '0');
                const departure = byDate.get(key);
                const cell = document.createElement(departure ? 'button' : 'span');
                cell.className = 'trip-calendar-day';
                cell.textContent = day;
                if (departure) {
                    const status = departure.dataset.seats;
                    cell.type = 'button';
                    cell.disabled = departure.disabled;
                    cell.dataset.date = key;
                    cell.setAttribute('aria-label', dayFormat.format(new Date(key)) + '. ' + status);
                    if (!departure.disabled) {
                        cell.addEventListener('click', () => {
                            needsDate = false;
                            departure.checked = true;
                            showSelection();
                            departure.dispatchEvent(new Event('change', { bubbles: true }));
                        });
                    }
                }
                dayGrid.append(cell);
            }
            showSelection();
        }

        for (const button of [prev, next]) {
            button.addEventListener('click', () => {
                const date = new Date(month + '-01T00:00:00Z');
                date.setUTCMonth(date.getUTCMonth() + Number(button.dataset.monthStep));
                month = date.toISOString().slice(0, 7);
                const firstAvailable = dates.find(item => !item.disabled && item.value.startsWith(month));
                for (const item of dates)
                    item.checked = !needsDate && item === firstAvailable;
                renderMonth();
                tripDates.dispatchEvent(new Event('change', { bubbles: true }));
                if (button.disabled)
                    (button === prev ? next : prev).focus();
            });
        }
        renderMonth();
        $('.trip-calendar', tripDates).hidden = false;
        $('.trip-list', tripDates).hidden = true;
    }

    const form = $('#booking-form');
    if (form) {

        const count = $('#travelers');
        let submitting = false;

        function updateLimits() {
            const selected = $('[name=departure]:checked', form);
            count.disabled = !selected;
            const warning = $('#capacity-warning', form);
            const submit = $('button[type=submit]', form);
            warning.hidden = true;
            submit.disabled = true;
            if (!selected) {
                $('#minus').disabled = true;
                $('#plus').disabled = true;
                $('#quote-total').textContent = '—';
                return;
            }
            const unavailable = $('#departure-warning');
            if (unavailable) unavailable.hidden = true;
            count.max = Math.min(10, Number(selected.dataset.free));
            submit.disabled = submitting || !count.validity.valid;
            if (count.validity.rangeOverflow && Number(selected.dataset.free) < 10) {
                warning.textContent = 'На эту дату осталось ' + selected.dataset.seats +
                    '. Уменьшите число туристов или выберите другую дату.';
                warning.hidden = false;
            }
            $('#minus').disabled = count.valueAsNumber <= 1;
            $('#plus').disabled = count.valueAsNumber >= Number(count.max);
            if (!count.validity.valid)
                $('#quote-total').textContent = warning.hidden ? 'От 1 до ' + count.max + ' туристов' : '—';
        }

        updateLimits();
        let quoteController;

        async function quote() {
            quoteController?.abort();
            quoteController = new AbortController();
            try {
                const data = await api('/api/quote/', new FormData(form), quoteController.signal);
                $('#quote-total').textContent = money(data.total);
            } catch (e) {
                if (e.name !== 'AbortError')
                    $('#quote-total').textContent = e.message;
            }
        }

        function recalculate() {
            updateLimits();
            quoteController?.abort();
            if (!count.disabled && count.validity.valid)
                quote();
        }

        if (count.valueAsNumber > 1) recalculate();
        count.addEventListener('input', recalculate);
        tripDates.addEventListener('change', recalculate);
        $('#minus').addEventListener('click', () => {
            if (count.validity.rangeOverflow)
                count.value = count.max;
            else
                count.stepDown();
            recalculate();
        });
        $('#plus').addEventListener('click', () => {
            count.stepUp();
            recalculate();
        });

        form.addEventListener('submit', async e => {

            e.preventDefault();
            if (submitting || count.disabled || !form.reportValidity())
                return;

            if (form.dataset.login) {
                const trip = new URL(location.href);
                trip.searchParams.set('departure', form.elements.departure.value);
                trip.searchParams.set('travelers', count.value);
                location.assign(form.dataset.login + '?next=' +
                    encodeURIComponent(trip.pathname + trip.search + '#schedule'));
                return;
            }
            submitting = true;
            updateLimits();

            const message = $('#booking-message');
            message.className = 'alert d-none';

            try {
                const fields = new FormData(form);
                const data = await api('/api/bookings/', fields);
                quoteController?.abort();
                const dateText = data.period;
                const panel = form.closest('.booking-panel');
                $('.card-title', panel).textContent = 'Заявка №' + data.id + ' создана';
                message.className = 'alert alert-success d-block mb-0';
                message.textContent = $('h1').textContent + ' · ' + dateText +
                    ' · ' + data.travelers_label;
                const total = document.createElement('strong');
                total.className = 'd-block mt-2 fs-2';
                total.textContent = 'Итого: ' + money(data.total);
                message.append(total);
                const link = document.createElement('a');
                link.href = '/bookings/';
                link.className = 'd-block mt-2';
                link.textContent = 'Перейти к моим заявкам →';
                message.append(link);
                $('.card-body', panel).replaceChildren(message);
                panel.scrollIntoView({ block: 'nearest' });
            }
            catch (error) {
                message.className = 'alert alert-danger';
                const labels = {
                    tour: 'Тур',
                    name: 'Имя',
                    email: 'Почта',
                    departure: 'Дата',
                    travelers: 'Туристов',
                    consent: 'Согласие'
                };
                message.textContent = error.data?.errors ? Object.entries(error.data.errors).flatMap(([key, errors]) => errors.map(item => (labels[key] || key) + ': ' + item.message)).join(' ') : error.message;
            }
            finally {
                submitting = false;
                if (form.isConnected)
                    updateLimits();
            }


        });


    }

})();
