from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from fastapi.responses import RedirectResponse

from energy_accounting.domain import EnergyType, Role


TITLES = {
    'dashboard': 'Главная панель',
    'appliances': 'Мои электроприборы',
    'analytics': 'Аналитика и отчеты',
    'tariffs': 'Смена тарифа',
    'settings': 'Счетчики и лимиты',
    'payments': 'История платежей',
    'requests': 'Входящие заявки',
    'tariff_admin': 'Справочник тарифов',
    'catalog': 'Справочник электроприборов',
    'statistics': 'Статистика по дому',
}
NAVIGATION = {
    Role.RESIDENT: ('dashboard', 'appliances', 'analytics', 'tariffs'),
    Role.ADMINISTRATOR: ('requests', 'tariff_admin', 'statistics'),
}


def shell(title, body, active='', user=None, notice=''):
    head = (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{e(title)} · ЭнергоУчёт</title><link rel="icon" href="data:,">'
        '<link rel="stylesheet" href="/static/app.css"><script defer src="/static/app.js"></script></head>'
    )
    if user is None:
        return (
            head + '<body class="auth-page"><main class="auth-stage"><section class="auth-card">'
            '<header class="auth-brand"><span class="bolt" aria-hidden="true">⚡</span></header>'
            f'<h1>{e(title)}</h1>{notice}{body}</section></main></body></html>'
        )

    admin = user.role == Role.ADMINISTRATOR
    prefix = 'admin' if admin else 'resident'
    routes = NAVIGATION[user.role]
    links = []
    for route in routes:
        current = ' active' if route == active else ''
        marker = ' aria-current="page"' if current else ''
        links.append(f'<a class="nav-item{current}"{marker} href="/{prefix}/{route}">{TITLES[route]}</a>')
    label, icon, icon_class = ('Админ Панель', '⚙', 'admin-icon') if admin else ('ЭнергоУчёт', '⚡', 'bolt')
    sidebar_class = 'sidebar admin-sidebar' if admin else 'sidebar'
    return (
        head + f'<body><div class="app-shell"><aside class="{sidebar_class}">'
        f'<a class="brand" href="/{prefix}/{routes[0]}"><span class="{icon_class}">{icon}</span>'
        f'<strong>{label}</strong></a><nav>{"".join(links)}</nav>'
        '<form method="post" action="/logout" class="logout-form"><button class="nav-item logout">Выход</button></form>'
        f'</aside><main class="main">{notice}<section class="content">{body}</section></main></div></body></html>'
    )


def notice_html(message='', kind='info'):
    if not message:
        return ''
    role = 'alert' if kind == 'error' else 'status'
    return f'<div class="notice {kind}" role="{role}">{e(message)}</div>'


def page_title(title, action=''):
    return f'<div class="page-heading"><h1>{e(title)}</h1>{action}</div>'


def table(headers, rows, empty='Записей пока нет.'):
    if not rows:
        return f'<div class="empty-state">{e(empty)}</div>'
    heading = ''.join(f'<th>{e(header)}</th>' for header in headers)
    body = ''.join('<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table></div>'


def e(value):
    return escape(str(value), quote=True)
def money(value):
    return f'{Decimal(value):,.2f}'.replace(',', ' ')

def quantity(value):
    text = f'{Decimal(value):,f}'.replace(',', ' ')
    return text.rstrip('0').rstrip('.') if '.' in text else text


def rate(value):
    return money(value) if value == value.quantize(Decimal('.01')) else quantity(value)


def tariff_label(t, short=False):
    if t.energyType==EnergyType.ELECTRICITY and t.name.startswith('Учебный базовый'):
        return 'Базовый' if short else 'Единый базовый'
    if t.name=='Учебный двухзонный':
        return 'Двухзонный' if short else 'Двухзонный (День/Ночь)'
    return t.name
def val(data, key, default=''):
    return data.get(key, [default])[0]


def option(value, label, selected=False):
    return f'<option value="{e(value)}" {"selected" if selected else ""}>{e(label)}</option>'


def redirect_notice(path, message, error=False):
    key = 'error' if error else 'message'
    return RedirectResponse(path + ('&' if '?' in path else '?') + urlencode({key: message}), 303)
