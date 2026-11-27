from __future__ import annotations

import argparse
import secrets
import tempfile
from datetime import datetime, timedelta
from decimal import Decimal
from html import escape
from pathlib import Path
from urllib.parse import parse_qs, quote

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from starlette.background import BackgroundTask

from energy_accounting.bootstrap import Application
from energy_accounting.domain import Appliance, DomainError, EnergyType, MeterReading, Resident, Role, Tariff, number
from energy_accounting.exporting import export_report
from energy_accounting.use_cases import month_range

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT/'data'/'energy.sqlite3'
DEMO_DB = ROOT/'data'/'demo.sqlite3'
DEMO = True
SESSIONS: dict[str, Application] = {}
app = FastAPI(title='ЭнергоУчёт')
MONTHS_RU=('Январь','Февраль','Март','Апрель','Май','Июнь','Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь')


def e(v): return escape(str(v), quote=True)
def money(v): return f'{Decimal(v):,.2f}'.replace(',', ' ')
def tariff_label(t):
    if t.energyType==EnergyType.ELECTRICITY and t.name.startswith('Учебный базовый'):
        return 'Единый базовый'
    if t.name=='Учебный двухзонный':
        return 'Двухзонный (День/Ночь)'
    return t.name
def val(data, key, default=''): return data.get(key, [default])[0]
def parse_form(raw): return {k:v for k,v in parse_qs(raw.decode('utf-8'), keep_blank_values=True).items()}


def session_for(request):
    sid=request.cookies.get('energy_session','')
    return SESSIONS.get(sid)


def session_id_for(request): return request.cookies.get('energy_session','')


def shell(title, body, active='', user=None, notice='', modal=False):
    if not user:
        return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} · ЭнергоУчёт</title><link rel="stylesheet" href="/static/app.css"></head><body class="auth-page"><main class="auth-stage"><section class="auth-card"><header class="auth-brand"><span class="bolt">ϟ</span></header><h1>{e(title)}</h1>{notice}{body}</section></main></body></html>'''
    admin=user.role==Role.ADMINISTRATOR
    nav=[('dashboard','Главная панель'),('appliances','Мои электроприборы'),('analytics','Аналитика и отчёты'),('tariffs','Смена тарифа')] if not admin else [('requests','Входящие заявки'),('tariff_admin','Справочник тарифов'),('statistics','Статистика по дому')]
    side=''.join(f'<a class="nav-item {"active" if route==active else ""}" href="/{"admin" if admin else "resident"}/{route}">{e(name)}</a>' for route,name in nav)
    rolelabel='Админ Панель' if admin else 'ЭнергоУчёт'
    icon='⚙️' if admin else 'ϟ'
    return f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(title)} · ЭнергоУчёт</title><link rel="stylesheet" href="/static/app.css"></head><body><div class="app-shell"><aside class="sidebar {'admin-sidebar' if admin else ''}"><a class="brand" href="/{'admin' if admin else 'resident'}/{'requests' if admin else 'dashboard'}"><span class="{'admin-icon' if admin else 'bolt'}">{icon}</span><strong>{rolelabel}</strong></a><nav>{side}</nav><form method="post" action="/logout" class="logout-form"><button class="nav-item logout">Выход</button></form></aside><main class="main">{notice}<section class="content">{body}</section></main></div></body></html>'''


def notice_html(message='', kind='info'):
    return f'<div class="notice {kind}">{e(message)}</div>' if message else ''


def page_title(title, action=''):
    return f'<div class="page-heading"><h1>{e(title)}</h1>{action}</div>'


def table(headers, rows, empty='Записей пока нет.'):
    if not rows:return f'<div class="empty-state">{e(empty)}</div>'
    return '<div class="table-wrap"><table><thead><tr>'+''.join(f'<th>{e(h)}</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{c}</td>' for c in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def chart(rows, title, cost=False):
    grouped={}
    for r in rows:
        d=r['date'].date(); grouped[d]=grouped.get(d,Decimal(0))+(r['cost'] if cost else r['day']+r['night'])
    if not grouped:return f'<section class="chart-panel"><div class="panel-title">{e(title)}</div><div class="chart-empty">Данные появятся после внесения показаний за период.</div></section>'
    values=sorted(grouped.items()); maxv=max(v for _,v in values) or Decimal(1)
    width=760;height=210;left=48;bottom=166;step=(width-left-18)/len(values)
    bars=[]
    for i,(day,v) in enumerate(values):
        h=float(v/maxv)*122;x=left+i*step
        bars.append(f'<rect x="{x:.1f}" y="{bottom-h:.1f}" width="{max(8,step*.58):.1f}" height="{h:.1f}" rx="4" fill="#2f68ee"/><text x="{x+step*.29:.1f}" y="185" text-anchor="middle">{day:%d.%m}</text>')
    return f'<section class="chart-panel"><div class="panel-title">{e(title)}</div><svg viewBox="0 0 {width} {height}" role="img" aria-label="{e(title)}"><line x1="{left}" y1="25" x2="{left}" y2="{bottom}"/><line x1="{left}" y1="{bottom}" x2="{width-15}" y2="{bottom}"/><text x="{left-8}" y="30" text-anchor="end">{money(maxv)}</text>{"".join(bars)}</svg></section>'


def comparison_chart(current, previous, title):
    if not current and not previous:
        return f'<section class="chart-panel"><div class="chart-empty">{e(title)}</div></section>'
    def group(rows):
        grouped={}
        for row in rows:
            day=row['date'].day
            grouped[day]=grouped.get(day,Decimal(0))+row['cost']
        return grouped
    now, before=group(current),group(previous)
    maximum=max([*now.values(),*before.values()],default=Decimal(0)) or Decimal(1)
    width,height,left,bottom=960,250,44,194
    step=(width-left-16)/31
    bars=[]
    for day in range(1,32):
        for vals,shift,color in ((before,-4,'#b8c8e6'),(now,4,'#2f68ee')):
            value=vals.get(day,Decimal(0)); h=float(value/maximum)*132
            x=left+(day-1)*step+shift
            bars.append(f'<rect x="{x:.1f}" y="{bottom-h:.1f}" width="7" height="{h:.1f}" rx="2" fill="{color}"/>')
        if day==1 or day%5==0:
            bars.append(f'<text x="{left+(day-1)*step+3:.1f}" y="218" text-anchor="middle">{day}</text>')
    return f'<section class="chart-panel"><div class="panel-title">{e(title)}</div><div class="chart-legend"><span><i class="legend-current"></i>Выбранный месяц</span><span><i class="legend-previous"></i>Предыдущий месяц</span></div><svg viewBox="0 0 {width} {height}" role="img" aria-label="{e(title)}"><line x1="{left}" y1="30" x2="{left}" y2="{bottom}"/><line x1="{left}" y1="{bottom}" x2="{width-10}" y2="{bottom}"/><text x="{left-8}" y="35" text-anchor="end">{money(maximum)}</text>{"".join(bars)}</svg></section>'


def meter_rows(a,user_id):
    meters=a.meters.findByResident(user_id); out=[]
    for m in meters:
        r=a.readings.findLastByMeter(m.id)
        out.append((m,r))
    return out


def render_dialog(title, content, cancel):
    return f'<div class="modal-backdrop"><section class="modal"><div class="modal-head"><h2>{e(title)}</h2><a class="close" href="{cancel}" aria-label="Закрыть">×</a></div>{content}</section></div>'


def modal_form(title, fields, action, submit, cancel, warning=''):
    fs=''.join(f'<label>{e(label)}{control}</label>' for label,control in fields)
    layout=' reading-fields' if title=='Внести показания счётчика' else ''
    content=f'<form method="post" action="{action}" class="form-stack modal-form{layout}"><div class="modal-fields">{fs}{notice_html(warning,"error") if warning else ""}</div><div class="modal-actions"><a class="button secondary" href="{cancel}">Отмена</a><button class="button primary">{e(submit)}</button></div></form>'
    return render_dialog(title,content,cancel)


def option(value,label,selected=False): return f'<option value="{e(value)}" {"selected" if selected else ""}>{e(label)}</option>'


def auth_page(message='', register=False, values=None):
    values=values or {}
    if register:
        body=f'''<div class="auth-tabs"><a href="/login">Вход</a><a class="selected" href="/register">Регистрация</a></div><form method="post" action="/register" class="form-stack auth-form"><label><span class="sr-only">ФИО</span><input name="fullName" required maxlength="150" value="{e(values.get('fullName',''))}" placeholder="ФИО"></label><label><span class="sr-only">Номер квартиры</span><input name="apartmentNumber" required maxlength="30" value="{e(values.get('apartmentNumber',''))}" placeholder="Номер квартиры"></label><label><span class="sr-only">Email</span><input name="email" type="email" required value="{e(values.get('email',''))}" placeholder="Email"></label><label><span class="sr-only">Пароль</span><input name="password" type="password" minlength="8" required placeholder="Пароль"></label><button class="button primary full">Зарегистрироваться</button></form>'''
    else:
        body=f'''<div class="auth-tabs"><a class="selected" href="/login">Вход</a><a href="/register">Регистрация</a></div><form method="post" action="/login" class="form-stack auth-form"><label><span class="sr-only">Email</span><input name="email" type="email" required value="{e(values.get('email',''))}" placeholder="Email (например, user@home.by)"></label><label><span class="sr-only">Пароль</span><input name="password" type="password" required placeholder="Пароль"></label><button class="button primary full">Войти</button></form>'''
    return HTMLResponse(shell('Регистрация' if register else 'Вход в систему',body,notice=notice_html(message,'error') if message else ''))


def page_response(a,route,request,message=''):
    u=a.session.user
    if not u:return RedirectResponse('/login',303)
    admin=u.role==Role.ADMINISTRATOR
    if route=='dashboard' and not admin:
        now=a.energy.clock(); start,end=month_range(now); ms=start
        cost=a.energy.calculateMonthlyCost(u.id); mt=meter_rows(a,u.id)
        tariff=a.tariffs.selected(u.id,EnergyType.ELECTRICITY)
        total=a.energy.consumption(u.id,EnergyType.ELECTRICITY)
        lim=a.limits.find(u.id,EnergyType.ELECTRICITY)
        exceeded=lim.isExceeded(total) if lim else False
        tariffcard=f'''<div class="stat-card"><span>Активный тариф</span><strong>{e(tariff.name if tariff else 'Не выбран')}</strong><small>{e(str(tariff.dayRate) if tariff else '—')} BYN / кВт·ч</small></div>'''
        cards=tariffcard+f'''<div class="stat-card"><span>Сумма к оплате</span><strong>{money(cost)} BYN</strong><small>за текущий месяц</small></div><div class="stat-card"><span>Статус лимита</span><strong class="{'danger' if exceeded else 'positive'}">{'Превышен на '+str(int((total-lim.monthlyLimitValue)/lim.monthlyLimitValue*100))+'%' if exceeded and lim.monthlyLimitValue else 'В пределах нормы' if lim else 'Лимит не задан'}</strong><small>{fmt_resource(total,EnergyType.ELECTRICITY)} / {fmt_resource(lim.monthlyLimitValue,EnergyType.ELECTRICITY) if lim else '—'}</small></div>'''
        chartrows=[]
        for m,r in mt:
            if m.energyType==EnergyType.ELECTRICITY:chartrows+=a.readings.intervals(m.id,ms,end)
        setup_link='<a class="setup-link" href="/resident/settings">Настроить счётчики и лимиты →</a>' if not mt or not lim else ''
        body=page_title(f'Дашборд Жильца (Кв. {u.apartmentNumber})',f'<a class="button primary" href="/resident/reading/new">＋ Внести показания</a>')+f'<div class="stat-grid">{cards}</div>'+chart(chartrows,'График потребления за текущий месяц')+setup_link
    elif route=='appliances' and not admin:
        items=a.appliances.findByResident(u.id)
        cards=''.join(f'''<article class="appliance-card"><strong>{e(x.name)}</strong><span>Мощность: {money(x.powerWatts)} Вт</span><form method="post" action="/resident/appliances/{x.id}/delete"><button class="text-danger">Удалить</button></form></article>''' for x in items)
        power=a.appliance.estimateConsumption(u.id)
        body=page_title('Мои электроприборы','<a class="button success" href="/resident/appliances/new">＋ Добавить прибор</a>')+f'<div class="appliance-grid">{cards or "<div class=empty-state>Приборы пока не добавлены.</div>"}</div><div class="power-summary"><span>Суммарная пиковая мощность подключенных приборов:</span><strong>{money(power)} кВт</strong></div>'
    elif route=='analytics' and not admin:
        q=request.query_params; period=q.get('period',a.energy.clock().strftime('%Y-%m')); res=q.get('resource','all')
        try:start=datetime.strptime(period+'-01','%Y-%m-%d')
        except ValueError:return RedirectResponse('/resident/analytics?message='+quote('Выберите корректный месяц.'),303)
        if res!='all' and res not in {t.value for t in EnergyType}:res='all'
        end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
        previous_start=(start-timedelta(days=1)).replace(day=1)
        current_rows=[];previous_rows=[]
        for m,_ in meter_rows(a,u.id):
            if res=='all' or res==m.energyType.value:
                current_rows.extend(a.readings.intervals(m.id,start,end))
                previous_rows.extend(a.readings.intervals(m.id,previous_start,start))
        options=option('all','Все ресурсы',res=='all')+''.join(option(t.value,t.label,res==t.value) for t in EnergyType)
        filters=f'''<form class="filters" method="get"><label><span class="sr-only">Период</span><select name="period" onchange="this.form.requestSubmit()">{month_options(period)}</select></label><label><span class="sr-only">Ресурс</span><select name="resource" onchange="this.form.requestSubmit()">{options}</select></label></form>'''
        export_link=f'<a class="button secondary" href="/resident/analytics/export?period={e(period)}&resource={e(res)}&format=pdf">Скачать PDF</a>'
        body=page_title('Аналитика и отчёты',export_link)+filters+comparison_chart(current_rows,previous_rows,'Столбчатая диаграмма расходов по дням и сравнение с прошлым месяцем')
    elif route=='settings' and not admin:
        meters=meter_rows(a,u.id)
        meter_list=table(['Ресурс','Номер счётчика','Последние показания'],[[e(m.energyType.label),e(m.serialNumber),'—' if r is None else f'{e(r.dayValue)} / {e(r.nightValue)}'] for m,r in meters],'Счётчики пока не добавлены.')
        meter_form=f'''<form method="post" action="/resident/meters" class="settings-form"><label>Ресурс<select name="energyType">{"".join(option(t.value,t.label) for t in EnergyType)}</select></label><label>Номер счётчика<input name="serialNumber" required maxlength="100"></label><button class="button primary">Добавить счётчик</button></form>'''
        limit_form=f'''<form method="post" action="/resident/limits" class="settings-form"><label>Ресурс<select name="energyType">{"".join(option(t.value,t.label) for t in EnergyType)}</select></label><label>Месячный лимит<input name="value" type="number" min="0" step="0.000001" required></label><button class="button primary">Сохранить лимит</button></form>'''
        body=page_title('Счётчики и лимиты')+f'<h2 class="section-title">Добавить счётчик</h2>{meter_form}<h2 class="section-title">Мои счётчики</h2>{meter_list}<h2 class="section-title">Месячный лимит потребления</h2>{limit_form}'
    elif route=='tariffs' and not admin:
        cards=[]
        available=sorted(a.tariff.listActive(),key=lambda t:(t.energyType!=EnergyType.ELECTRICITY,t.id))
        for t in available:
            cur=a.tariffs.selected(u.id,t.energyType);current=cur and cur.id==t.id
            if t.energyType==EnergyType.ELECTRICITY and t.nightRate!=t.dayRate:
                rate=f'{money(t.dayRate)} День / {money(t.nightRate)} Ночь'
            else:
                rate=f'{money(t.dayRate)} BYN / {t.energyType.unit}'
            cards.append(f'''<article class="tariff-card {'current' if current else ''}">{'<span class="tag">Текущий</span>' if current else ''}<h2>{e(tariff_label(t))}</h2><strong>{rate}</strong>{'<span class="button disabled">Активен</span>' if current else f'<a class="button secondary" href="/resident/tariffs/{t.id}/confirm">Выбрать тариф</a>'}</article>''')
        body=page_title('Каталог доступных тарифов')+f'<div class="tariff-grid">{"".join(cards) or "<div class=empty-state>Тарифы пока не добавлены.</div>"}</div>'
        if request.url.path.endswith('/confirm'):
            try:t=a.tariffs.findById(int(request.path_params['tariff_id']))
            except: t=None
            if t: body+=render_dialog('Подтверждение смены тарифа',f'<p>Вы действительно хотите отправить заявку на переход на тариф <b>«{e(t.name)} ({money(t.dayRate)} BYN)»</b>?</p><p class="muted">Заявка будет рассмотрена администратором в течение 24 часов.</p><form method="post" action="/resident/tariffs/{t.id}/request" class="modal-actions"><a class="button secondary" href="/resident/tariffs">Отмена</a><button class="button primary">Подтвердить</button></form>','/resident/tariffs')
    elif route=='requests' and admin:
        rows=[]
        for r in a.requests.pending():
            u2=a.users.findById(r.residentId);t=a.tariffs.findById(r.tariffId);cur=a.tariffs.selected(u2.id,t.energyType)
            actions=f'''<form class="inline" method="post" action="/admin/requests/{r.id}/approve"><button class="button tiny success">Одобрить</button></form><form class="inline" method="post" action="/admin/requests/{r.id}/reject"><button class="button tiny danger">Отклонить</button></form>'''
            rows.append([f'Кв. {e(u2.apartmentNumber)} ({e(u2.fullName.split()[0])})',e(cur.name if cur else '—'),e(t.name),actions])
        body=page_title('Входящие заявки на смену тарифа')+table(['Квартира','Текущий тариф','Желаемый тариф','Действия'],rows,'Новых заявок нет.')
    elif route=='tariff_admin' and admin:
        tariffs=a.tariffs.findAll();rows=[]
        for t in tariffs:
            rate=f'{e(t.dayRate)} / {e(t.nightRate)}' if t.energyType==EnergyType.ELECTRICITY and t.nightRate!=t.dayRate else e(t.dayRate)
            rows.append([e(tariff_label(t)),e(t.energyType.label),rate,f'<a href="/admin/tariffs/{t.id}/edit">Изменить</a>'])
        body=page_title('Справочник тарифов','<a class="button primary" href="/admin/tariffs/new">＋ Добавить тариф</a>')+table(['Название','Ресурс','Ставка (BYN)','Действие'],rows,'Тарифов пока нет.')
        if request.url.path.endswith('/new') or '/edit' in request.url.path:
            tid=request.path_params.get('tariff_id'); t=a.tariffs.findById(int(tid)) if tid else None
            fields=[('Название',f'<input name="name" required value="{e(t.name if t else "")}">'),('Ресурс',f'<select name="energyType">{"".join(option(x.value,x.label,t and t.energyType==x) for x in EnergyType)}</select>'),('Ставка, BYN',f'<input name="dayRate" type="number" min="0" step="0.000001" value="{e(t.dayRate if t else "")}">'),('Ночная ставка, BYN',f'<input name="nightRate" type="number" min="0" step="0.000001" value="{e(t.nightRate if t else "")}">'),('Статус',f'<select name="active">{option("1","Активен",not t or t.isActive)}{option("0","Неактивен",t and not t.isActive)}</select>')]
            body+=modal_form('Изменить тариф' if t else 'Добавить тариф',fields,f'/admin/tariffs/{t.id if t else "new"}', 'Сохранить','/admin/tariff_admin')
    elif route=='statistics' and admin:
        people=a.users.residents()
        total=sum((a.energy.consumption(p.id,EnergyType.ELECTRICITY) for p in people),Decimal(0))
        over=sum(1 for p in people if (lim:=a.limits.find(p.id,EnergyType.ELECTRICITY)) and lim.isExceeded(a.energy.consumption(p.id,EnergyType.ELECTRICITY)))
        body=page_title('Сводная статистика потребления по дому')+f'<div class="stat-grid"><div class="stat-card"><span>Всего подключено квартир</span><strong>{len({p.apartmentNumber for p in people})}</strong></div><div class="stat-card"><span>Общий расход ({MONTHS_RU[a.energy.clock().month-1]})</span><strong>{money(total)} кВт·ч</strong></div><div class="stat-card"><span>Квартир с перерасходом</span><strong class="danger">{over}</strong></div></div><section class="chart-panel"><div class="chart-empty">Общий график нагрузки на домовую сеть по месяцам</div></section>'
    else:
        return RedirectResponse('/admin/requests' if admin else '/resident/dashboard',303)
    if route=='dashboard' and request.url.path.endswith('/reading/new'):
        mt=meter_rows(a,u.id)
        if mt:
            meter,last=mt[0]
            day_default=last.dayValue+(Decimal('12.5') if meter.energyType==EnergyType.ELECTRICITY else Decimal(1)) if last else ''
            night_default=last.nightValue+Decimal(5) if last and meter.energyType==EnergyType.ELECTRICITY else Decimal(0)
            fields=[('Счётчик',f'<select name="meterId">'+''.join(option(m.id,f'{m.energyType.label} (№{m.serialNumber})',idx==0) for idx,(m,r) in enumerate(mt))+'</select>'),('День (T1)', f'<input name="dayValue" type="number" min="0" step="0.000001" value="{e(day_default)}" required>'),('Ночь (T2)',f'<input name="nightValue" type="number" min="0" step="0.000001" value="{e(night_default)}" required>')]
            body+=modal_form('Внести показания счётчика',fields,'/resident/reading','Сохранить','/resident/dashboard')
        else:
            body+=render_dialog('Счётчик не найден','<p>Перед вводом показаний добавьте счётчик в личном кабинете.</p><div class="modal-actions"><a class="button secondary" href="/resident/dashboard">Отмена</a><a class="button primary" href="/resident/settings">Добавить счётчик</a></div>','/resident/dashboard')
    if route=='appliances' and request.url.path.endswith('/new'):
        fields=[('Название','<input name="name" required>'),('Мощность, Вт','<input name="power" type="text" inputmode="decimal" placeholder="Например, 350" required>')]
        body+=modal_form('Добавить электроприбор',fields,'/resident/appliances','Добавить прибор','/resident/appliances')
    if message: notice=notice_html(message)
    else: notice=''
    return HTMLResponse(shell(title_for(route),body,active=route,user=u,notice=notice))


def fmt_resource(v,typ):return f'{money(v)} {typ.unit}'
def month_options(value):
    current=datetime.now().replace(day=1)
    opts=[]
    for i in range(12):
        year,month=divmod(current.year*12+current.month-1-i,12)
        label=f'{MONTHS_RU[month]} {year}'
        key=f'{year:04d}-{month+1:02d}'
        opts.append(option(key,label,value==key))
    return ''.join(opts)
def title_for(route):return {'dashboard':'Главная панель','appliances':'Мои электроприборы','analytics':'Аналитика и отчёты','tariffs':'Смена тарифа','requests':'Входящие заявки','tariff_admin':'Справочник тарифов','statistics':'Статистика по дому'}.get(route,'ЭнергоУчёт')


@app.get('/static/app.css')
async def css():return FileResponse(Path(__file__).parent/'static'/'app.css',media_type='text/css')

@app.get('/',response_class=HTMLResponse)
async def home(request:Request):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    route='requests' if a.session.user.role==Role.ADMINISTRATOR else 'dashboard'
    return page_response(a,route,request)

@app.get('/login',response_class=HTMLResponse)
async def login_page(request:Request):
    if session_for(request):return RedirectResponse('/',303)
    return auth_page(request.query_params.get('error',''))

@app.post('/login')
async def login(request:Request):
    form=parse_form(await request.body());a=Application(DEMO_DB if DEMO else DB)
    try:
        a.auth.login(val(form,'email'),val(form,'password'))
    except (DomainError,ValueError):
        a.db.close();return RedirectResponse('/login?error='+quote('Неверный email или пароль.'),303)
    sid=secrets.token_urlsafe(32);SESSIONS[sid]=a
    response=RedirectResponse('/',303);response.set_cookie('energy_session',sid,httponly=True,samesite='lax',secure=False,max_age=28800);return response

@app.get('/register',response_class=HTMLResponse)
async def register_page(request:Request):return auth_page(request.query_params.get('error',''),True)

@app.post('/register')
async def register(request:Request):
    form=parse_form(await request.body());a=Application(DEMO_DB if DEMO else DB)
    try:
        user=Resident(0,val(form,'fullName'),val(form,'email'),' ',Role.RESIDENT,val(form,'apartmentNumber'))
        a.auth.register(user,val(form,'password'));a.auth.login(user.email,val(form,'password'))
    except (DomainError,ValueError) as ex:
        a.db.close();return auth_page(str(ex),True,{k:val(form,k) for k in ('fullName','email','apartmentNumber')})
    sid=secrets.token_urlsafe(32);SESSIONS[sid]=a
    response=RedirectResponse('/',303);response.set_cookie('energy_session',sid,httponly=True,samesite='lax',max_age=28800);return response

@app.post('/logout')
async def logout(request:Request):
    sid=session_id_for(request);a=SESSIONS.pop(sid,None)
    if a:a.session.logout();a.db.close()
    response=RedirectResponse('/login',303);response.delete_cookie('energy_session');return response

async def page_route(request,route):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    msg=request.query_params.get('message','')
    return page_response(a,route,request,msg)

for route in ['dashboard','appliances','analytics','tariffs']:
    async def get_res(request:Request, route=route):return await page_route(request,route)
    app.get('/resident/'+route,response_class=HTMLResponse)(get_res)

@app.get('/resident/settings',response_class=HTMLResponse)
async def resident_settings(request:Request):return await page_route(request,'settings')

for route in ['requests','tariff_admin','statistics']:
    async def get_admin(request:Request, route=route):return await page_route(request,route)
    app.get('/admin/'+route,response_class=HTMLResponse)(get_admin)

@app.get('/resident/reading/new',response_class=HTMLResponse)
async def reading_new(request:Request):return await page_route(request,'dashboard')
@app.post('/resident/reading')
async def reading_save(request:Request):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    f=parse_form(await request.body())
    try:
        mid=int(val(f,'meterId'));dt=datetime.now();r=MeterReading(0,mid,number(val(f,'dayValue')),number(val(f,'nightValue','0')),dt)
        a.energy.addReading(mid,r);return RedirectResponse('/resident/dashboard?message=Показания%20сохранены',303)
    except (ValueError,DomainError) as ex:return RedirectResponse('/resident/dashboard?message='+quote(str(ex)),303)

@app.post('/resident/meters')
async def meter_add(request:Request):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    f=parse_form(await request.body())
    try:a.energy.addMeter(val(f,'serialNumber'),EnergyType(val(f,'energyType')));msg='Счётчик добавлен'
    except (DomainError,ValueError) as ex:msg=str(ex)
    return RedirectResponse('/resident/settings?message='+quote(msg),303)

@app.post('/resident/limits')
async def limit_save(request:Request):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    f=parse_form(await request.body())
    try:a.energy.setLimit(EnergyType(val(f,'energyType')),val(f,'value'));msg='Лимит сохранён'
    except (DomainError,ValueError) as ex:msg=str(ex)
    return RedirectResponse('/resident/settings?message='+quote(msg),303)

@app.get('/resident/appliances/new',response_class=HTMLResponse)
async def appliance_new(request:Request):return await page_route(request,'appliances')
@app.post('/resident/appliances')
async def appliance_add(request:Request):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    f=parse_form(await request.body())
    try:a.appliance.addAppliance(Appliance(0,a.session.user.id,val(f,'name'),number(val(f,'power'))));msg='Прибор добавлен'
    except (DomainError,ValueError) as ex:msg=str(ex)
    return RedirectResponse('/resident/appliances?message='+quote(msg),303)
@app.post('/resident/appliances/{item_id}/delete')
async def appliance_delete(request:Request,item_id:int):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    try:a.appliance.removeAppliance(item_id);msg='Прибор удалён'
    except DomainError as ex:msg=str(ex)
    return RedirectResponse('/resident/appliances?message='+quote(msg),303)

@app.get('/resident/tariffs/{tariff_id}/confirm',response_class=HTMLResponse)
async def tariff_confirm(request:Request,tariff_id:int):return await page_route(request,'tariffs')
@app.post('/resident/tariffs/{tariff_id}/request')
async def tariff_request(request:Request,tariff_id:int):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    try:a.tariff.requestChange(tariff_id);msg='Заявка отправлена'
    except DomainError as ex:msg=str(ex)
    return RedirectResponse('/resident/tariffs?message='+quote(msg),303)

@app.get('/admin/tariffs/new',response_class=HTMLResponse)
async def tariff_new(request:Request):return await page_route(request,'tariff_admin')
@app.get('/admin/tariffs/{tariff_id}/edit',response_class=HTMLResponse)
async def tariff_edit(request:Request,tariff_id:int):return await page_route(request,'tariff_admin')
@app.post('/admin/tariffs/{key}')
async def tariff_save(request:Request,key:str):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    f=parse_form(await request.body())
    try:
        tid=0 if key=='new' else int(key);existing=a.tariffs.findById(tid) if tid else None
        typ=existing.energyType if existing else EnergyType(val(f,'energyType'))
        t=Tariff(tid,val(f,'name'),typ,number(val(f,'dayRate')),number(val(f,'nightRate')),val(f,'active','1')=='1')
        if tid:a.tariff.updateTariff(t)
        else:a.tariff.createTariff(t)
        msg='Тариф сохранён'
    except (DomainError,ValueError) as ex:msg=str(ex)
    return RedirectResponse('/admin/tariff_admin?message='+quote(msg),303)

@app.post('/admin/requests/{request_id}/{decision}')
async def decide(request:Request,request_id:int,decision:str):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    try:a.tariff.decideRequest(request_id,decision=='approve');msg='Решение сохранено'
    except DomainError as ex:msg=str(ex)
    return RedirectResponse('/admin/requests?message='+quote(msg),303)

@app.get('/resident/analytics/export')
async def export(request:Request):
    a=session_for(request)
    if not a:return RedirectResponse('/login',303)
    q=request.query_params
    try:
        if q.get('period'):
            start=datetime.strptime(q['period']+'-01','%Y-%m-%d');end=(start.replace(day=28)+timedelta(days=4)).replace(day=1)
        else:
            start=datetime.strptime(q.get('from',''),'%Y-%m-%d');end=datetime.strptime(q.get('to',''),'%Y-%m-%d')
        reports=[]
        for m,r in meter_rows(a,a.session.user.id):
            if q.get('resource','all') in ('all',m.energyType.value):reports.append(a.analytics.buildReport(m.id,start,end))
        suffix=q.get('format','pdf');tmp=tempfile.NamedTemporaryFile(delete=False,suffix='.'+suffix);tmp.close()
        export_report(tmp.name,reports,a.meters)
        return FileResponse(tmp.name,filename=f'energy-report.{suffix}',media_type={'pdf':'application/pdf','xlsx':'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','csv':'text/csv'}.get(suffix,'application/octet-stream'),background=BackgroundTask(Path(tmp.name).unlink,missing_ok=True))
    except (ValueError,DomainError) as ex:return HTMLResponse(shell('Ошибка',notice_html(str(ex),'error'),user=a.session.user),status_code=400)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--host',default='127.0.0.1');parser.add_argument('--port',type=int,default=8000);parser.add_argument('--no-demo',action='store_true');args=parser.parse_args()
    global DEMO;DEMO=not args.no_demo
    if DEMO:
        seed=Application(DEMO_DB);seed.seedDemo();seed.db.close()
    print(f'ЭнергоУчёт: http://{args.host}:{args.port}')
    uvicorn.run(app,host=args.host,port=args.port)

if __name__=='__main__':main()
