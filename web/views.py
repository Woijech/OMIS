from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote, urlencode

from fastapi.responses import HTMLResponse, RedirectResponse

from energy_accounting.domain import DomainError, EnergyType, Role
from energy_accounting.exporting import report_summary
from energy_accounting.ports import IObserver
from energy_accounting.use_cases import month_range, previous_period_start

from .charts import MONTHS_RU, bar_chart, period_labels, period_series
from .html import TITLES, e, money, notice_html, option, page_title, quantity, rate, shell, table, tariff_label, val


class DashboardPresenter(IObserver):
    def __init__(self, system):
        self.system = system
        self.notifications = []

    def renderDashboard(self):
        return dashboard(self.system, self.system.session.require(Role.RESIDENT))

    @staticmethod
    def highlightErrorFields(control, name, fields):
        if name in fields:
            return control.replace('name=', 'aria-invalid="true" name=', 1)
        return control

    def displayNotification(self, message='', error=''):
        alerts = notice_html(error, 'error') + notice_html(message)
        alerts += ''.join(notice_html(text, 'warning') for text in dict.fromkeys(self.notifications))
        self.notifications.clear()
        return alerts

    def showReport(self, r):
        meter = self.system.meters.findById(r.meterId)
        return [(row['date'], [e(meter.serialNumber), meter.energyType.label, quantity(row['day']),
                               quantity(row['night']), money(row['cost'])]) for row in r.rows]

    def update(self, message, userId):
        user = self.system.session.user
        if user and userId in (0, user.id):
            self.notifications.append(message)


def meter_rows(a, user_id):
    return [(meter, a.readings.findLastByMeter(meter.id)) for meter in a.meters.findByResident(user_id)]


def render_dialog(title, content, cancel, close=True):
    dismiss = f'<a class="close" href="{cancel}" aria-label="Закрыть">×</a>' if close else ''
    return f'<div class="modal-backdrop"><section class="modal" role="dialog" tabindex="-1" aria-modal="true" aria-labelledby="modal-title"><div class="modal-head"><h2 id="modal-title">{e(title)}</h2>{dismiss}</div>{content}</section></div>'


def modal_form(title, fields, action, submit, cancel, error=None):
    invalid = getattr(error, 'fields', ())
    fs = ''.join(
        f'<label><span>{e(label)}</span>{DashboardPresenter.highlightErrorFields(control, name, invalid)}</label>'
        for name, label, control in fields
    )
    layout = ' reading-fields' if title == 'Внести показания счетчика' else ''
    content = (f'<form method="post" action="{action}" class="form-stack modal-form{layout}">'
               f'<div class="modal-fields">{fs}{notice_html(str(error), "error") if error else ""}</div>'
               f'<div class="modal-actions"><a class="button secondary" data-dismiss href="{cancel}">Отмена</a>'
               f'<button class="button primary">{e(submit)}</button></div></form>')
    return render_dialog(title, content, cancel)


def auth_page(message='', register=False, values=None, invalid=()):
    values=values or {}
    if register:
        body=f'''<div class="auth-tabs"><a href="/login">Вход</a><a class="selected" href="/register">Регистрация</a></div><form method="post" action="/register" class="form-stack auth-form"><label><span class="sr-only">ФИО</span><input name="fullName" autocomplete="name" required maxlength="150" value="{e(values.get('fullName',''))}" placeholder="ФИО"></label><label><span class="sr-only">Номер квартиры</span><input name="apartmentNumber" required maxlength="30" value="{e(values.get('apartmentNumber',''))}" placeholder="Номер квартиры"></label><label><span class="sr-only">Email</span><input name="email" type="email" autocomplete="email" required value="{e(values.get('email',''))}" placeholder="Email"></label><label><span class="sr-only">Пароль</span><input name="password" type="password" autocomplete="new-password" minlength="8" required placeholder="Пароль"></label><button class="button primary full">Зарегистрироваться</button></form>'''
    else:
        body=f'''<div class="auth-tabs"><a class="selected" href="/login">Вход</a><a href="/register">Регистрация</a></div><form method="post" action="/login" class="form-stack auth-form"><label><span class="sr-only">Email</span><input name="email" type="email" autocomplete="email" required value="{e(values.get('email',''))}" placeholder="Email (например, user@home.by)"></label><label><span class="sr-only">Пароль</span><input name="password" type="password" autocomplete="current-password" required placeholder="Пароль"></label><button class="button primary full">Войти</button></form>'''
    for field in invalid:
        body = body.replace(f'name="{field}"', f'name="{field}" aria-invalid="true"', 1)
    return HTMLResponse(shell('Регистрация' if register else 'Вход в систему',body,notice=notice_html(message,'error') if message else ''))


def analytics_page(controller, request, base):
    a = controller.system
    q = request.query_params
    now = a.energy.clock()
    try:
        start, end, window, resource, reports = controller.report_data(q)
    except (ValueError, OverflowError) as error:
        return page_title('Аналитика и отчеты') + notice_html(
            str(error) if isinstance(error, DomainError) else 'Выберите корректный период.', 'error'
        ) + f'<a class="button secondary" href="{base}">Вернуться к текущему месяцу</a>'
    date_control = {
        'month': f'<select name="period" aria-label="Месяц" data-autosubmit>{month_options(start, now)}</select>',
        'week': f'<input type="date" name="date" aria-label="Дата недели" value="{start:%Y-%m-%d}" data-autosubmit>',
        'year': f'<input type="number" min="1" max="9998" required name="year" aria-label="Год" value="{start.year}" data-autosubmit>',
        'custom': f'<input type="hidden" name="from" value="{start:%Y-%m-%d}"><input type="hidden" name="to" value="{end:%Y-%m-%d}">',
    }[window]
    options = option('all', 'Все ресурсы', resource == 'all') + ''.join(
        option(typ.value, typ.label, resource == typ.value) for typ in EnergyType
    )
    filters = (f'<form class="filters" action="{base}"><input type="hidden" name="window" value="{window}">{date_control}'
               f'<select name="resource" aria-label="Ресурс" data-autosubmit>{options}</select>'
               '<noscript><button class="button secondary">Показать</button></noscript></form>')
    params = {k: v for k, v in q.items() if k != 'format'}
    export_url = e(base+'/export?'+urlencode(params | {'format': 'pdf'}))
    actions = f'<a class="button secondary pdf-button" href="{export_url}">Скачать PDF</a>'
    period_links = ''.join(
        f'<a class="button secondary" {"aria-current=page" if key == window else ""} '
        f'href="{e(base+"?"+urlencode({"window": key, "resource": resource}))}">{label}</a>'
        for key, label in (('week', 'Неделя'), ('month', 'Месяц'), ('year', 'Год'))
    )
    chart = ''
    if window != 'custom':
        previous_start = previous_period_start(start, end)
        meter_ids = [r.meterId for r in reports]
        previous = [row for mid in meter_ids for row in a.readings.intervals(mid, previous_start, start)]
        current = [row for report in reports for row in report.rows]
        cost = lambda row: row['cost']
        current_values = period_series(current, start, end, window, cost)
        previous_values = period_series(previous, previous_start, start, window, cost)
        count = max(len(current_values), len(previous_values))
        title = ('Столбчатая диаграмма расходов по дням и сравнение с прошлым месяцем' if window == 'month'
                 else 'Динамика расходов и сравнение с прошлым периодом')
        chart = bar_chart(title, period_labels(start, count, window), current_values, previous_values)
    summary = []
    history = []
    admin = a.session.user.role == Role.ADMINISTRATOR
    if not admin:
        for report in reports:
            history.extend(controller.presenter.showReport(report))
    totals = report_summary(reports, a.meters)
    for typ in EnergyType:
        if resource not in ('all', typ.value):
            continue
        total, average, comparison, cost = totals.get(typ, (0, 0, None, 0))
        summary.append([typ.label, f'{quantity(total)} {typ.unit}', f'{money(average)} {typ.unit}',
                        f'{comparison:+.1f}%' if comparison is not None else '—', money(cost)])
    end_label = end-timedelta(days=1)
    summary_table = table(['Ресурс', 'Расход', 'В среднем за день', 'К прошлому периоду', 'Начислено (BYN)'], summary)
    details = '' if admin else (
        '<h2 class="section-title">Интервалы показаний</h2>'
        + table(['Дата', 'Счетчик', 'Ресурс', 'T1', 'T2', 'Начислено (BYN)'],
                [[f'{at:%d.%m.%Y %H:%M}', *cells] for at, cells in sorted(history, key=lambda x:x[0], reverse=True)],
                'За выбранный период новых показаний нет.')
    )
    extra_exports = ''.join(f'<a class="button secondary" href="{e(base+"/export?"+urlencode(params | {"format": key}))}">{label}</a>'
                            for key, label in (('xlsx', 'Скачать Excel'), ('csv', 'Скачать CSV')))
    return (page_title('Аналитика и отчеты', actions) + filters + chart
            + f'<div class="section-actions"><div class="period-links" aria-label="Период">{period_links}</div>'
              f'<div class="period-links">{extra_exports}</div></div>'
            + f'<h2 class="section-title">Итоги за {start:%d.%m.%Y} – {end_label:%d.%m.%Y}</h2>'
            + summary_table + '<p class="muted">Пиковые часы можно определить по почасовым показаниям.</p>' + details)


def dashboard(a, user):
    start, end = month_range(a.energy.clock())
    meters = meter_rows(a, user.id)
    tariff = a.tariffs.selected(user.id, EnergyType.ELECTRICITY)
    cost = a.energy.calculateMonthlyCost(user.id)
    limit = a.limits.find(user.id, EnergyType.ELECTRICITY)
    usage = a.energy.consumption(user.id, EnergyType.ELECTRICITY, start, end)
    exceeded = bool(limit and limit.isExceeded(usage))
    limit_label = 'Лимит не задан'
    if limit:
        limit_label = 'В пределах нормы'
        if exceeded:
            limit_label = f'Превышен на {((usage/limit.monthlyLimitValue-1)*100):.0f}%'
    title = page_title(f'Дашборд Жильца (Кв. {user.apartmentNumber})',
                       '<a class="button primary" href="/resident/reading/new">+ Внести показания</a>')
    cards = (f'<div class="stat-grid"><div class="stat-card"><span>Активный тариф</span>'
             f'<strong>{e(tariff_label(tariff, short=True) if tariff else "Не выбран")}</strong></div>'
             f'<div class="stat-card"><span>Сумма к оплате</span><strong>{money(cost)} BYN</strong></div>'
             f'<div class="stat-card"><span>Статус лимита</span>'
             f'<strong class="{"danger-text" if exceeded else ""}">{limit_label}</strong></div></div>')
    electricity = [row for m, last in meters if m.energyType == EnergyType.ELECTRICITY
                   for row in a.readings.intervals(m.id, start, end)]
    values = period_series(electricity, start, end, 'month', lambda row: row['day']+row['night'])
    chart = bar_chart('График потребления за текущий месяц', period_labels(start, len(values), 'month'),
                      values, unit='кВт·ч')
    limits = []
    for typ in EnergyType:
        configured = a.limits.find(user.id, typ)
        used = a.energy.consumption(user.id, typ, start, end)
        status = 'Лимит не задан' if not configured else (
            '<strong class="danger-text">Лимит превышен</strong>' if configured.isExceeded(used) else 'В пределах нормы'
        )
        limits.append([typ.label, fmt_resource(used, typ), fmt_resource(configured.monthlyLimitValue, typ) if configured else '—', status])
    history = [(r.readingDate, m, r) for m, _ in meters for r in reversed(a.readings.all(m.id)[-10:])]
    readings = [[f'{at:%d.%m.%Y %H:%M}', e(m.serialNumber), m.energyType.label, quantity(r.dayValue),
                 quantity(r.nightValue) if m.energyType == EnergyType.ELECTRICITY else '—']
                for at, m, r in sorted(history, key=lambda x: x[0], reverse=True)[:10]]
    return (title + cards + chart
            + '<div class="section-actions"><h2>Потребление и лимиты</h2><a href="/resident/settings">Настроить счетчики и лимиты</a></div>'
            + table(['Ресурс', 'Израсходовано', 'Лимит', 'Статус'], limits)
            + '<h2 class="section-title">Последние показания</h2>'
            + table(['Дата', 'Счетчик', 'Ресурс', 'T1 / Значение', 'T2'], readings)
            + '<div class="section-actions"><a href="/resident/payments">История платежей</a></div>')


def dashboard_page(controller, request, dialog, form, error):
    a = controller.system
    u = a.session.user
    body = controller.presenter.renderDashboard()
    if dialog != 'reading' and not request.url.path.endswith('/reading/new'):
        return body
    mt = meter_rows(a, u.id)
    if mt:
        meter, last = next(((m,r) for m,r in mt if str(m.id) == val(form,'meterId')), mt[0])
        is_electric = meter.energyType == EnergyType.ELECTRICITY
        options = ''.join(
            f'<option value="{m.id}" {"selected" if m == meter else ""} data-electric="{int(m.energyType == EnergyType.ELECTRICITY)}" '
            f'data-day="{e(r.dayValue if r else "")}" data-night="{e(r.nightValue if r else "")}">'
            f'{e(m.energyType.label)} (№{e(m.serialNumber)})</option>' for m,r in mt
        )
        fields = [
            ('meterId', 'Счетчик', f'<select name="meterId">{options}</select>'),
            ('dayValue', 'День (T1)' if is_electric else 'Текущее показание',
             f'<input name="dayValue" inputmode="decimal" required value="{e(val(form,"dayValue"))}" placeholder="{e(last.dayValue if last else "")}">'),
            ('nightValue', 'Ночь (T2)', f'<input name="nightValue" inputmode="decimal" '
             f'{"required" if is_electric else "disabled"} value="{e(val(form,"nightValue"))}" placeholder="{e(last.nightValue if last else "")}">'),
        ]
        body += modal_form('Внести показания счетчика', fields, '/resident/reading', 'Сохранить', '/resident/dashboard', error)
    else:
        body += render_dialog('Счетчик не найден','<p>Перед вводом показаний добавьте счетчик в личном кабинете.</p><div class="modal-actions"><a class="button secondary" href="/resident/dashboard">Отмена</a><a class="button primary" href="/resident/settings">Добавить счетчик</a></div>','/resident/dashboard')
    return body


def appliances_page(a, u, request, dialog, form, error):
    items=a.appliances.findByResident(u.id)
    cards=''.join(f'''<article class="appliance-card"><strong>{e(x.name)}</strong><span>Мощность: {quantity(x.powerWatts)} Вт</span><form method="post" action="/resident/appliances/{x.id}/delete"><button class="text-danger">Удалить</button></form></article>''' for x in items)
    power=a.appliance.estimateConsumption(u.id)
    body=page_title('Мои электроприборы','<a class="button success" href="/resident/appliances/new">+ Добавить прибор</a>')+f'<div class="appliance-grid">{cards or "<div class=empty-state>Приборы пока не добавлены.</div>"}</div><div class="power-summary"><span>Суммарная пиковая мощность подключенных приборов:</span><strong>{money(power)} кВт</strong></div>'
    if dialog == 'appliance' or request.url.path.endswith('/new'):
        catalog = ''.join(f'<option value="{e(item["name"])}" data-power="{e(item["power"])}"></option>'
                          for item in a.appliances.catalog())
        fields = [('name','Название',f'<input name="name" list="appliance-catalog" required maxlength="150" value="{e(val(form,"name"))}">'
                   f'<datalist id="appliance-catalog">{catalog}</datalist>'),
                  ('powerWatts','Мощность, Вт',f'<input name="power" inputmode="decimal" value="{e(val(form,"power"))}" placeholder="Например, 350" required>')]
        body += modal_form('Добавить электроприбор',fields,'/resident/appliances','Добавить прибор','/resident/appliances',error)
    return body


def payments_page(a, u, form, error):
    rows = [[e(date.fromisoformat(r['paid_on']).strftime('%d.%m.%Y')), money(r['amount'])]
            for r in a.payments.history(u.id)]
    payment_form = (f'<form method="post" class="settings-form" action="/resident/payments">'
                    f'<label>Дата платежа<input name="paidOn" type="date" max="{a.energy.clock():%Y-%m-%d}" '
                    f'value="{e(val(form,"paidOn",a.energy.clock().date()))}" required></label>'
                    f'<label>Сумма, BYN<input name="amount" inputmode="decimal" value="{e(val(form,"amount"))}" required></label>'
                    '<button class="button primary">Записать платеж</button></form>')
    body = (page_title('История платежей') + (notice_html(str(error),'error') if error else '')
            + payment_form + '<h2 class="section-title">Записанные платежи</h2>'
            + table(['Дата платежа', 'Сумма (BYN)'], rows, 'Платежи еще не записаны.'))
    return body


def settings_page(a, u):
    meters=meter_rows(a,u.id)
    meter_list=table(['Ресурс','Номер счётчика','Последние показания'],[[e(m.energyType.label),e(m.serialNumber),'—' if r is None else f'{e(r.dayValue)} / {e(r.nightValue)}'] for m,r in meters],'Счётчики пока не добавлены.')
    meter_form=f'''<form method="post" action="/resident/meters" class="settings-form"><label>Ресурс<select name="energyType">{"".join(option(t.value,t.label) for t in EnergyType)}</select></label><label>Номер счётчика<input name="serialNumber" required maxlength="100"></label><button class="button primary">Добавить счётчик</button></form>'''
    limit_form=f'''<form method="post" action="/resident/limits" class="settings-form"><label>Ресурс<select name="energyType">{"".join(option(t.value,t.label) for t in EnergyType)}</select></label><label>Месячный лимит<input name="value" inputmode="decimal" required></label><button class="button primary">Сохранить лимит</button></form>'''
    body=page_title('Счётчики и лимиты')+f'<h2 class="section-title">Добавить счётчик</h2>{meter_form}<h2 class="section-title">Мои счётчики</h2>{meter_list}<h2 class="section-title">Месячный лимит потребления</h2>{limit_form}'
    return body


def tariffs_page(a, u, request):
    cards = []
    resource = request.query_params.get('resource', EnergyType.ELECTRICITY.value)
    if resource not in {typ.value for typ in EnergyType}:
        resource = EnergyType.ELECTRICITY.value
    current = a.tariffs.selected(u.id, EnergyType(resource))
    available = [t for t in a.tariff.listActive() if t.energyType.value == resource]
    if current and not current.isActive:
        available.append(current)
    for t in available:
        selected = current and current.id == t.id
        if t.nightRate != t.dayRate:
            price = f'<strong class="night-rate">{rate(t.dayRate)} День / {rate(t.nightRate)} Ночь</strong>'
        else:
            price = f'<strong>{rate(t.dayRate)} <small>BYN / {e(t.energyType.unit)}</small></strong>'
        action = ('<span class="button disabled">Активен</span>' if selected else
                  f'<a class="button secondary" href="/resident/tariffs/{t.id}/confirm">Выбрать тариф</a>')
        cards.append(f'<article class="tariff-card {"current" if selected else ""}">'
                     f'{"<span class=tag>Текущий</span>" if selected else ""}'
                     f'<h2>{e(tariff_label(t))}</h2>{price}{action}</article>')
    filters = ''.join(f'<a href="/resident/tariffs?resource={typ.value}" class="button secondary" '
                      f'{"aria-current=page" if typ.value == resource else ""}>{typ.label}</a>'
                      for typ in EnergyType)
    statuses = {'PENDING':'На рассмотрении', 'APPROVED':'Одобрена', 'REJECTED':'Отклонена'}
    history = [[e(r['name']), e(datetime.fromisoformat(r['created_at']).strftime('%d.%m.%Y %H:%M')),
                e(statuses[r['status']])] for r in a.requests.history(u.id)]
    body = (page_title('Каталог доступных тарифов')
            + f'<div class="tariff-grid">{"".join(cards) or "<div class=empty-state>Доступных тарифов пока нет.</div>"}</div>'
            + f'<div class="period-links tariff-filters" aria-label="Ресурсы">{filters}</div>'
            + '<h2 class="section-title">Мои заявки</h2>'
            + table(['Тариф', 'Дата подачи', 'Статус'], history, 'Вы пока не отправляли заявки.'))
    if request.url.path.endswith('/confirm'):
        t = a.tariffs.findById(request.path_params['tariff_id'])
        selected = a.tariffs.selected(u.id,t.energyType) if t else None
        if not t or not t.isActive or (selected and selected.id == t.id):
            return RedirectResponse('/resident/tariffs?error='+quote('Тариф недоступен для выбора.'), 303)
        cancel = f'/resident/tariffs?resource={t.energyType.value}'
        price = rate(t.dayRate) if t.dayRate == t.nightRate else f'{rate(t.dayRate)} / {rate(t.nightRate)}'
        content = (f'<p>Вы действительно хотите отправить заявку на переход на тариф '
                   f'<b>«{e(tariff_label(t))} ({price} BYN)»</b>?</p>'
                   '<p class="muted">Заявка будет рассмотрена администратором в течение 24 часов.</p>'
                   f'<form method="post" action="/resident/tariffs/{t.id}/request" class="modal-actions">'
                   f'<a class="button secondary" data-dismiss href="{cancel}">Отмена</a>'
                   '<button class="button primary">Подтвердить</button></form>')
        body += render_dialog('Подтверждение смены тарифа', content, cancel, close=False)
    return body


def requests_page(a):
    rows=[]
    for r in a.requests.pending():
        u2=a.users.findById(r.residentId);t=a.tariffs.findById(r.tariffId);cur=a.tariffs.selected(u2.id,t.energyType)
        actions=f'''<form class="inline" method="post" action="/admin/requests/{r.id}/approve"><button class="button tiny success">Одобрить</button></form><form class="inline" method="post" action="/admin/requests/{r.id}/reject"><button class="button tiny danger">Отклонить</button></form>'''
        rows.append([f'Кв. {e(u2.apartmentNumber)} ({e(u2.fullName.split()[0])})',e(tariff_label(cur, short=True) if cur else '—'),f'<strong>{e(tariff_label(t, short=True))}</strong>',actions])
    body=page_title('Входящие заявки на смену тарифа')+table(['Квартира','Текущий тариф','Желаемый тариф','Действия'],rows,'Новых заявок нет.')
    return body


def catalog_page(a, request, dialog, form, error):
    items = a.appliances.catalog()
    rows = [[e(item['name']), quantity(item['power']),
             f'<a href="/admin/appliances/{item["id"]}/edit">Изменить</a> '
             f'<form class="inline" method="post" action="/admin/appliances/{item["id"]}/delete">'
             '<button class="text-danger">Удалить</button></form>'] for item in items]
    body = (page_title('Справочник электроприборов', '<a class="button primary" href="/admin/appliances/new">+ Добавить прибор</a>')
            + table(['Название', 'Мощность (Вт)', 'Действия'], rows, 'Справочник пока пуст.'))
    if dialog == 'catalog' or request.url.path.endswith(('/new','/edit')):
        key = request.path_params.get('item_id', request.path_params.get('key', 'new'))
        item = next((item for item in items if str(item['id']) == str(key)), None)
        if key != 'new' and not item:
            return redirect_notice('/admin/appliances','Прибор не найден в справочнике.', True)
        fields = [
            ('name', 'Название', f'<input name="name" required maxlength="150" value="{e(val(form,"name",item["name"] if item else ""))}">'),
            ('powerWatts', 'Мощность, Вт', f'<input name="power" required inputmode="decimal" value="{e(val(form,"power",item["power"] if item else ""))}">'),
        ]
        body += modal_form('Изменить прибор' if item else 'Добавить прибор', fields, f'/admin/appliances/{key}',
                           'Сохранить', '/admin/appliances', error)
    return body


def tariff_admin_page(a, request, dialog, form, error):
    resource = request.query_params.get('resource', EnergyType.ELECTRICITY.value)
    tariffs = [t for t in a.tariffs.findAll() if t.energyType.value == resource]
    rows = []
    for t in tariffs:
        price = rate(t.dayRate) if t.nightRate == t.dayRate else f'{rate(t.dayRate)} / {rate(t.nightRate)}'
        name = tariff_label(t, short=t.dayRate != t.nightRate)
        inactive = ' <small class="muted">Неактивен</small>' if not t.isActive else ''
        rows.append([f'<strong>{e(name)}</strong>{inactive}', e(t.energyType.label), price,
                     f'<a href="/admin/tariffs/{t.id}/edit">Изменить</a>'])
    filters = ''.join(f'<a class="button secondary" href="/admin/tariff_admin?resource={typ.value}" '
                      f'{"aria-current=page" if typ.value == resource else ""}>{typ.label}</a>'
                      for typ in EnergyType)
    body = (page_title('Справочник тарифов', f'<a class="button primary" href="/admin/tariffs/new?resource={e(resource)}">+ Добавить тариф</a>')
            + table(['Название','Ресурс','Ставка (BYN)','Действие'], rows, 'Тарифов пока нет.')
            + f'<div class="period-links tariff-filters" aria-label="Ресурсы">{filters}</div>'
            + '<div class="section-actions"><a href="/admin/appliances">Справочник электроприборов</a></div>')
    if dialog == 'tariff' or request.url.path.endswith(('/new', '/edit')):
        tid = request.path_params.get('tariff_id', request.path_params.get('key', 'new'))
        t = a.tariffs.findById(tid) if tid != 'new' else None
        if tid != 'new' and not t:
            return RedirectResponse('/admin/tariff_admin?error='+quote('Тариф не найден.'), 303)
        typ = t.energyType.value if t else val(form, 'energyType', resource)
        type_options = ''.join(option(x.value, x.label, typ == x.value) for x in EnergyType)
        fields = [
            ('name', 'Название', f'<input name="name" required maxlength="150" value="{e(val(form,"name",t.name if t else ""))}">'),
            ('energyType', 'Ресурс', f'<select name="energyType" {"disabled" if t else ""}>{type_options}</select>'),
            ('dayRate', 'Дневная ставка, BYN', f'<input name="dayRate" required inputmode="decimal" value="{e(val(form,"dayRate",t.dayRate if t else ""))}">'),
            ('nightRate', 'Ночная ставка, BYN', f'<input name="nightRate" inputmode="decimal" value="{e(val(form,"nightRate",t.nightRate if t else ""))}">'),
            ('active', 'Статус', f'<select name="active">{option("1","Активен",val(form,"active", "1" if not t or t.isActive else "0")=="1")}{option("0","Неактивен",val(form,"active", "1" if not t or t.isActive else "0")=="0")}</select>'),
        ]
        body += modal_form('Изменить тариф' if t else 'Добавить тариф', fields, f'/admin/tariffs/{tid}',
                           'Сохранить', f'/admin/tariff_admin?resource={e(typ)}', error)
    return body


def statistics_page(a):
    people = a.users.residents()
    start, end = month_range(a.energy.clock())
    apartments = {p.apartmentNumber for p in people}
    totals, over = {}, set()
    for typ in EnergyType:
        totals[typ] = Decimal(0)
        for person in people:
            amount = a.energy.consumption(person.id, typ, start, end)
            totals[typ] += amount
            limit = a.limits.find(person.id, typ)
            if typ == EnergyType.ELECTRICITY and limit and limit.isExceeded(amount):
                over.add(person.apartmentNumber)
    month_starts = [start]
    for _ in range(11):
        month_starts.insert(0, (month_starts[0]-timedelta(days=1)).replace(day=1))
    electric_meters = [m for p in people for m in a.meters.findByResident(p.id) if m.energyType == EnergyType.ELECTRICITY]
    monthly = {key: Decimal(0) for key in month_starts}
    for meter in electric_meters:
        for row in a.readings.intervals(meter.id, month_starts[0], end):
            key = row['date'].replace(day=1,hour=0,minute=0,second=0,microsecond=0)
            monthly[key] += row['day'] + row['night']
    chart = bar_chart('Общий график нагрузки на домовую сеть по месяцам',
                      [f'{MONTHS_RU[at.month-1][:3].lower()}' for at in month_starts],
                      list(monthly.values()), unit='кВт·ч')
    cost = sum(a.energy.calculateMonthlyCost(p.id) for p in people)
    body = (page_title('Сводная статистика потребления по дому')
            + f'<div class="stat-grid admin-metrics"><div class="stat-card"><span>Всего подключено квартир</span>'
              f'<strong>{len(apartments)}</strong></div><div class="stat-card"><span>Общий расход ({MONTHS_RU[start.month-1]})</span>'
              f'<strong>{fmt_resource(totals[EnergyType.ELECTRICITY], EnergyType.ELECTRICITY)}</strong></div>'
              f'<div class="stat-card"><span>Квартир с перерасходом</span><strong class="danger-text">{len(over)}</strong></div></div>'
            + chart + '<div class="section-actions"><h2>Расход по ресурсам</h2><a href="/admin/analytics">Аналитика и отчеты</a></div>'
            + table(['Ресурс','Общий расход'], [[typ.label,fmt_resource(value,typ)] for typ,value in totals.items()])
            + f'<p>Начислено за текущий месяц <strong>{money(cost)} BYN</strong></p>')
    return body


RESIDENT_PAGES = {'dashboard', 'appliances', 'payments', 'settings', 'tariffs', 'analytics'}
ADMIN_PAGES = {'requests', 'catalog', 'tariff_admin', 'statistics', 'analytics'}


def page_response(controller, route, request, message='', *, dialog='', form=None, error=None):
    system = controller.system
    user = system.session.require()
    admin = user.role == Role.ADMINISTRATOR
    if route not in (ADMIN_PAGES if admin else RESIDENT_PAGES):
        return RedirectResponse('/admin/requests' if admin else '/resident/dashboard', 303)
    form = form or {}

    match route:
        case 'dashboard':
            body = dashboard_page(controller, request, dialog, form, error)
        case 'analytics':
            body = analytics_page(controller, request, '/admin/analytics' if admin else '/resident/analytics')
        case 'appliances':
            body = appliances_page(system, user, request, dialog, form, error)
        case 'payments':
            body = payments_page(system, user, form, error)
        case 'settings':
            body = settings_page(system, user)
        case 'tariffs':
            body = tariffs_page(system, user, request)
        case 'requests':
            body = requests_page(system)
        case 'catalog':
            body = catalog_page(system, request, dialog, form, error)
        case 'tariff_admin':
            body = tariff_admin_page(system, request, dialog, form, error)
        case 'statistics':
            body = statistics_page(system)

    if isinstance(body, RedirectResponse):
        return body
    notice = controller.presenter.displayNotification(message, request.query_params.get('error', ''))
    return HTMLResponse(shell(TITLES[route], body, active=route, user=user, notice=notice),
                        status_code=422 if error else 200)


def fmt_resource(value, energy_type):
    return f'{quantity(value)} {energy_type.unit}'


def month_options(selected, current):
    value = selected.strftime('%Y-%m')
    opts=[]
    if not 0 <= (current.year-selected.year)*12+current.month-selected.month < 12:
        opts.append(option(value, f'{MONTHS_RU[selected.month-1]} {selected.year}', True))
    for i in range(min(12, (current.year-1)*12+current.month)):
        year,month=divmod(current.year*12+current.month-1-i,12)
        label=f'{MONTHS_RU[month]} {year}'
        key=f'{year:04d}-{month+1:02d}'
        opts.append(option(key,label,value==key))
    return ''.join(opts)
