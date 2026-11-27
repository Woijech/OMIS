from __future__ import annotations

import logging
import sqlite3
import tkinter as tk
from datetime import datetime, timedelta
from decimal import Decimal
from tkinter import filedialog, ttk

from .domain import (Appliance, DomainError, EnergyType, MeterReading, Resident, Role, Tariff, number)
from .exporting import export_report
from .ports import IObserver
from .use_cases import month_range

BG = '#f5f7fa'
INK = '#172438'
MUTED = '#475569'
BLUE = '#1d4ed8'
SIDE = '#1e293b'
RED = '#b91c1c'


def fmt(value, digits=2):
    return f'{value:,.{digits}f}'.replace(',', ' ')


class DashboardPresenter(IObserver):
    def __init__(self, controller):
        self.controller = controller
        self.lastReport = None

    def renderDashboard(self):
        self.controller.navigate('dashboard')

    def highlightErrorFields(self, fields):
        for name, widget in self.controller.fields.items():
            if isinstance(widget, ttk.Entry):
                widget.configure(style='Error.TEntry' if name in fields else 'TEntry')

    def displayNotification(self, message):
        self.controller.status.set(message)

    def showReport(self, r):
        self.lastReport = r
        self.displayNotification(f'Отчёт сформирован. Расход {fmt(r.totalDay+r.totalNight)}; стоимость {fmt(r.totalCost)} BYN.')

    def update(self, message, userId):
        user = self.controller.app.session.user
        if user and userId in (0, user.id):
            self.displayNotification(message)


class UIController:
    def __init__(self, root, app, demo=False):
        self.root, self.app, self.demo = root, app, demo
        self.authUseCase, self.energyUseCase = app.auth, app.energy
        self.applianceUseCase, self.analyticsUseCase, self.tariffUseCase = app.appliance, app.analytics, app.tariff
        self.presenter = DashboardPresenter(self)
        app.notifier.registerObserver(self.presenter)
        self.status = tk.StringVar()
        self.controls, self.fields, self.dialogFields = {}, {}, {}
        self.reports = []
        self.dialog = None
        self.route = 'login'
        root.title('ЭнергоУчёт · Лабораторная работа 2')
        root.geometry('1180x800')
        root.minsize(980, 700)
        root.configure(bg=BG)
        root.report_callback_exception = self.callbackError
        root.protocol('WM_DELETE_WINDOW', self.close)
        root.bind_all('<MouseWheel>', self.scrollBody)
        root.bind_all('<Button-4>', lambda e: self.scrollBody(e, -1))
        root.bind_all('<Button-5>', lambda e: self.scrollBody(e, 1))
        self.configureStyles()
        self.navigate('login')

    def scrollBody(self, event, units=None):
        if self.dialog is None and self.route not in ('login', 'register'):
            self.bodyCanvas.yview_scroll(units if units is not None else (-1 if event.delta > 0 else 1), 'units')

    def configureStyles(self):
        s = ttk.Style(self.root)
        s.theme_use('clam')
        s.configure('.', font=('DejaVu Sans', 10), background=BG, foreground=INK)
        s.configure('TFrame', background=BG)
        s.configure('Card.TFrame', background='white')
        s.configure('TLabel', background=BG, foreground=INK)
        s.configure('Muted.TLabel', foreground=MUTED)
        s.configure('Title.TLabel', font=('DejaVu Sans', 19, 'bold'))
        s.configure('Sub.TLabel', font=('DejaVu Sans', 12, 'bold'))
        s.configure('TButton', padding=(14, 9), background='#e2e8f0', foreground=INK)
        s.map('TButton', background=[('active', '#cbd5e1'), ('disabled', '#e5e7eb')],
              foreground=[('disabled', '#64748b')])
        s.configure('Primary.TButton', background=BLUE, foreground='white')
        s.map('Primary.TButton', background=[('active', '#1e40af'), ('disabled', '#cbd5e1')],
              foreground=[('disabled', '#475569')])
        s.configure('Nav.TButton', background=SIDE, foreground='white', anchor='w', borderwidth=0)
        s.map('Nav.TButton', background=[('active', '#334155')])
        s.configure('Current.Nav.TButton', background=BLUE, foreground='white')
        s.map('Current.Nav.TButton', background=[('active', '#1e40af')])
        s.configure('TEntry', padding=7, fieldbackground='white')
        s.configure('Error.TEntry', bordercolor=RED, lightcolor=RED, darkcolor=RED)
        s.configure('TCombobox', padding=6, fieldbackground='white')
        s.configure('Treeview', rowheight=34, background='white', fieldbackground='white')
        s.configure('Treeview.Heading', font=('DejaVu Sans', 10, 'bold'), padding=8)
        s.map('Treeview', background=[('selected', BLUE)], foreground=[('selected', 'white')])

    def button(self, parent, text, command, key, primary=False, **kwargs):
        b = ttk.Button(parent, text=text, command=command, style='Primary.TButton' if primary else 'TButton', cursor='hand2', **kwargs)
        self.controls[key] = b
        return b

    def label(self, parent, text, style='TLabel', **kwargs):
        w = ttk.Label(parent, text=text, style=style, **kwargs)
        w.pack(anchor='w', pady=(0, 10))
        return w

    def callbackError(self, exc, value, tb):
        logging.error('Ошибка обработчика интерфейса', exc_info=(exc, value, tb))
        self.status.set('Не удалось выполнить действие. Подробности в консоли; данные сохранены.')

    def runAction(self, action, success=None, refresh=None, close=False):
        try:
            self.presenter.highlightErrorFields([])
            result = action()
            if close:
                self.closeDialog()
            if refresh:
                self.navigate(refresh)
            if success:
                self.status.set(success)
            return result
        except (DomainError, ValueError, sqlite3.Error, OSError) as error:
            self.presenter.highlightErrorFields(getattr(error, 'fields', ()))
            self.status.set(str(error) if not isinstance(error, sqlite3.Error) else 'Ошибка хранилища. Проверьте доступ к файлу базы данных.')
            if self.dialog:
                self.dialogError.set(self.status.get())
            return None

    def navigate(self, route):
        resident_routes = {'dashboard', 'appliances', 'analytics', 'tariffs'}
        admin_routes = {'requests', 'tariff_admin', 'statistics'}
        if route in resident_routes:
            self.app.session.require(Role.RESIDENT)
        elif route in admin_routes:
            self.app.session.require(Role.ADMINISTRATOR)
        elif route not in {'login', 'register'}:
            raise DomainError('Неизвестный экран.')
        self.closeDialog()
        self.route = route
        self.controls, self.fields = {}, {}
        self.status.set('')
        for w in self.root.winfo_children():
            w.destroy()
        self.root.unbind('<Return>')
        footer = ttk.Frame(self.root, padding=(18, 8))
        footer.pack(side='bottom', fill='x')
        ttk.Label(footer, textvariable=self.status, wraplength=940, foreground=INK).pack(anchor='w')
        if self.demo:
            ttk.Label(footer, text='ДЕМОНСТРАЦИОННЫЕ ДАННЫЕ · Учебные тарифы, не действующие ставки', style='Muted.TLabel').pack(anchor='w')
        if route in ('login', 'register'):
            self.authScreen(route)
            return
        shell = ttk.Frame(self.root)
        shell.pack(fill='both', expand=True)
        nav = tk.Frame(shell, bg=SIDE, width=230)
        nav.pack(side='left', fill='y')
        nav.pack_propagate(False)
        user = self.app.session.user
        tk.Label(nav, text='ЭнергоУчёт' if user.role == Role.RESIDENT else 'Админ Панель', bg=SIDE, fg='white', font=('DejaVu Sans', 17, 'bold')).pack(anchor='w', padx=20, pady=(24, 10))
        tk.Label(nav, text=('Квартира '+user.apartmentNumber) if user.role == Role.RESIDENT else user.department, bg=SIDE, fg='#cbd5e1', wraplength=190).pack(anchor='w', padx=20, pady=(0, 20))
        routes = [('dashboard', 'Главная панель'), ('appliances', 'Мои электроприборы'), ('analytics', 'Аналитика и отчёты'), ('tariffs', 'Смена тарифа')] if user.role == Role.RESIDENT else [('requests', 'Входящие заявки'), ('tariff_admin', 'Справочник тарифов'), ('statistics', 'Статистика по дому')]
        for target, name in routes:
            b = self.button(nav, ('●  ' if target == route else '    ')+name, lambda target=target: self.navigate(target), 'nav.'+target)
            b.configure(style='Current.Nav.TButton' if target == route else 'Nav.TButton')
            b.pack(fill='x', padx=12, pady=4)
        self.button(nav, 'Выход', self.logout, 'logout').pack(side='bottom', fill='x', padx=16, pady=20)
        outer = ttk.Frame(shell)
        outer.pack(fill='both', expand=True)
        canvas = tk.Canvas(outer, bg=BG, highlightthickness=0)
        scroll = ttk.Scrollbar(outer, orient='vertical', command=canvas.yview)
        scroll.pack(side='right', fill='y')
        canvas.pack(fill='both', expand=True)
        canvas.configure(yscrollcommand=scroll.set)
        self.body = ttk.Frame(canvas, padding=24)
        window = canvas.create_window((0, 0), window=self.body, anchor='nw')
        self.body.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(window, width=e.width))
        self.bodyCanvas = canvas
        {'dashboard': self.dashboard, 'appliances': self.applianceScreen, 'analytics': self.analyticsScreen,
         'tariffs': self.tariffScreen, 'requests': self.requestsScreen, 'tariff_admin': self.tariffAdminScreen,
         'statistics': self.statisticsScreen}[route]()

    def logout(self):
        self.app.session.logout()
        self.reports = []
        self.presenter.lastReport = None
        self.navigate('login')

    def authScreen(self, route):
        holder = ttk.Frame(self.root)
        holder.pack(expand=True)
        card = ttk.Frame(holder, padding=30)
        card.pack()
        self.label(card, 'Регистрация' if route == 'register' else 'Вход в систему', 'Title.TLabel')
        tabs = ttk.Frame(card)
        tabs.pack(fill='x', pady=(5, 18))
        for target, title in [('login', 'Вход'), ('register', 'Регистрация')]:
            self.button(tabs, title, lambda target=target: self.navigate(target), 'auth.'+target, primary=target == route).pack(side='left', expand=True, fill='x')
        specs = [('fullName', 'ФИО'), ('apartmentNumber', 'Номер квартиры')] if route == 'register' else []
        specs += [('email', 'Email'), ('password', 'Пароль (от 8 символов)')]
        self.authValues = {}
        for name, title in specs:
            ttk.Label(card, text=title).pack(anchor='w', pady=(8, 4))
            var = tk.StringVar()
            entry = ttk.Entry(card, textvariable=var, width=38, show='•' if name == 'password' else '')
            entry.pack(fill='x')
            self.authValues[name] = var
            self.fields[name] = entry
        def submit():
            def action():
                values = {k: v.get() for k, v in self.authValues.items()}
                if route == 'register':
                    user = Resident(0, values['fullName'], values['email'], '', Role.RESIDENT, values['apartmentNumber'])
                    self.authUseCase.register(user, values['password'])
                self.authUseCase.login(values['email'], values['password'])
                self.navigate('dashboard' if self.app.session.user.role == Role.RESIDENT else 'requests')
            self.runAction(action)
        self.button(card, 'Зарегистрироваться' if route == 'register' else 'Войти', submit, 'auth.submit', True).pack(fill='x', pady=(20, 12))
        self.root.bind('<Return>', lambda e: submit())
        if self.demo:
            self.label(card, 'Жилец: resident@demo.local / ResidentDemo2026!\nАдминистратор: admin@demo.local / AdminDemo2026!', 'Muted.TLabel')
        self.fields[specs[0][0]].focus_set()

    def heading(self, title):
        row = ttk.Frame(self.body)
        row.pack(fill='x', pady=(0, 20))
        ttk.Label(row, text=title, style='Title.TLabel', wraplength=700).pack(side='left')
        return row

    def table(self, parent, columns, rows, key, height=7):
        frame = ttk.Frame(parent)
        frame.pack(fill='x', pady=(8, 16))
        tree = ttk.Treeview(frame, columns=[c[0] for c in columns], show='headings', height=height, selectmode='browse')
        for name, title, width in columns:
            tree.heading(name, text=title)
            tree.column(name, width=width, minwidth=65, stretch=True)
        for id, values in rows:
            tree.insert('', 'end', iid=str(id), values=values)
        y = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        x = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=y.set, xscrollcommand=x.set)
        tree.grid(row=0, column=0, sticky='nsew')
        y.grid(row=0, column=1, sticky='ns')
        x.grid(row=1, column=0, sticky='ew')
        frame.columnconfigure(0, weight=1)
        self.controls[key] = tree
        return tree

    def selected(self, key):
        selection = self.controls[key].selection()
        if not selection:
            raise DomainError('Сначала выберите строку в таблице.')
        return int(selection[0])

    def chart(self, parent, rows, title, field='consumption'):
        self.label(parent, title, 'Sub.TLabel')
        canvas = tk.Canvas(parent, bg='white', height=210, highlightthickness=1, highlightbackground='#cbd5e1')
        canvas.pack(fill='x', pady=(0, 20))
        grouped = {}
        for row in rows:
            day = row['date'].date()
            grouped[day] = grouped.get(day, Decimal(0)) + (row['cost'] if field == 'cost' else row['day']+row['night'])
        def draw(event=None):
            canvas.delete('all')
            w = max(canvas.winfo_width(), 300)
            if not grouped:
                canvas.create_text(w/2, 100, text='Нет интервалов расхода. Внесите начальные и последующие показания.', fill=MUTED, width=w-60)
                return
            maximum = max(grouped.values()) or Decimal(1)
            canvas.create_line(65, 20, 65, 165, w-20, 165, fill=MUTED)
            canvas.create_text(55, 22, text=fmt(maximum, 1), anchor='e', fill=MUTED)
            canvas.create_text(55, 165, text='0', anchor='e', fill=MUTED)
            step = (w-100) / len(grouped)
            for i, (day, value) in enumerate(sorted(grouped.items())):
                x = 75+i*step
                h = float(value/maximum)*130
                canvas.create_rectangle(x, 165-h, x+max(2,step*.65), 165, fill=BLUE, outline='')
                if len(grouped) < 16 or i % max(1,len(grouped)//8) == 0:
                    canvas.create_text(x+step*.3, 185, text=day.strftime('%d.%m'), fill=MUTED)
                if len(grouped) < 9:
                    canvas.create_text(x+step*.3, max(15,155-h), text=fmt(value, 1), fill=INK)
        canvas.bind('<Configure>', draw)
        return canvas

    def dashboard(self):
        user = self.app.session.user
        head = self.heading('Дашборд жильца · кв. '+user.apartmentNumber)
        self.button(head, 'Внести показания', self.handleInputReading, 'reading.add', True).pack(side='right')
        self.label(self.body, 'Сумма за текущий месяц: '+fmt(self.energyUseCase.calculateMonthlyCost(user.id))+' BYN', 'Sub.TLabel')
        self.label(self.body, 'Расчёт по интервалам, завершённым в этом месяце. Первый ввод задаёт начальные показания.', 'Muted.TLabel', wraplength=780)
        rows = []
        for energyType in EnergyType:
            current = self.app.tariffs.selected(user.id, energyType)
            limit = self.app.limits.find(user.id, energyType)
            used = self.energyUseCase.consumption(user.id, energyType)
            status = ('Превышен' if limit.isExceeded(used) else 'В норме') if limit else 'Не задан'
            rows.append((energyType.value, [energyType.label, fmt(used)+' '+energyType.unit,
                         fmt(limit.monthlyLimitValue) if limit else 'Не задан', status, current.name if current else 'Не выбран']))
        self.table(self.body, [('resource','Ресурс',130), ('used','Расход',110), ('limit','Лимит',85), ('state','Статус',100), ('tariff','Тариф',170)], rows, 'limits.table', 4)
        actions = ttk.Frame(self.body)
        actions.pack(fill='x', pady=(0, 20))
        self.button(actions, 'Добавить счётчик', self.addMeterDialog, 'meter.add').pack(side='left', padx=(0,10))
        self.button(actions, 'Настроить лимит', self.limitDialog, 'limit.edit').pack(side='left')
        meters = self.app.meters.findByResident(user.id)
        meter_rows = []
        for m in meters:
            last = self.app.readings.findLastByMeter(m.id)
            meter_rows.append((m.id, [m.serialNumber, m.energyType.label, str(last.dayValue) if last else 'Нет показаний', str(last.nightValue) if last else '', last.readingDate.strftime('%d.%m.%Y %H:%M') if last else '']))
        self.label(self.body, 'Счётчики и последние показания', 'Sub.TLabel')
        self.table(self.body, [('serial','Номер',120), ('resource','Ресурс',140), ('day','День / значение',120), ('night','Ночь',85), ('date','Дата',150)], meter_rows, 'meters.table', min(4,max(1,len(meter_rows))))
        if not meters:
            self.label(self.body, 'Добавьте счётчик и выберите тариф в разделе «Смена тарифа».', 'Muted.TLabel')
        start, end = month_range(self.app.energy.clock())
        chart_rows = [r for m in meters if m.energyType == EnergyType.ELECTRICITY for r in self.app.readings.intervals(m.id, start, end)]
        self.chart(self.body, chart_rows, 'Расход электричества по датам ввода · кВт·ч')

    def openDialog(self, title):
        self.closeDialog()
        self.dialog = tk.Toplevel(self.root)
        self.dialog.title(title)
        self.dialog.transient(self.root)
        self.dialog.resizable(False, False)
        self.dialog.protocol('WM_DELETE_WINDOW', self.closeDialog)
        self.dialog.bind('<Escape>', lambda e: self.closeDialog())
        frame = ttk.Frame(self.dialog, padding=24)
        frame.pack(fill='both', expand=True)
        self.label(frame, title, 'Sub.TLabel')
        self.dialogFields = {}
        self.fields = {}
        self.dialogError = tk.StringVar()
        ttk.Label(frame, textvariable=self.dialogError, foreground=RED, wraplength=480).pack(side='bottom', fill='x', pady=(10,0))
        self.dialog.grab_set()
        return frame

    def closeDialog(self):
        if self.dialog and self.dialog.winfo_exists():
            self.dialog.grab_release()
            self.dialog.destroy()
        self.dialog = None
        self.dialogFields = {}
        self.fields = {}

    def field(self, parent, name, title, default='', choices=None, readonly=False):
        ttk.Label(parent, text=title).pack(anchor='w', pady=(10,4))
        var = tk.StringVar(value=str(default))
        if choices is None:
            widget = ttk.Entry(parent, textvariable=var, width=48)
        else:
            widget = ttk.Combobox(parent, textvariable=var, values=choices, state='readonly' if readonly else 'normal', width=46)
        widget.pack(fill='x')
        self.dialogFields[name] = var
        self.fields[name] = widget
        if len(self.fields) == 1:
            widget.focus_set()
        return var

    def dialogButtons(self, parent, submit, text='Сохранить'):
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=(22,0))
        self.button(row, 'Отмена', self.closeDialog, 'dialog.cancel').pack(side='left')
        self.button(row, text, submit, 'dialog.submit', True).pack(side='right')
        self.dialog.bind('<Return>', lambda e: submit())

    def handleInputReading(self):
        meters = self.app.meters.findByResident(self.app.session.user.id)
        if not meters:
            self.status.set('Сначала добавьте счётчик.')
            return
        frame = self.openDialog('Внести показания счётчика')
        options = {f'{m.energyType.label} · {m.serialNumber}': m for m in meters}
        self.field(frame, 'meter', 'Счётчик', next(iter(options)), list(options), True)
        self.field(frame, 'dayValue', 'День T1 / значение')
        self.field(frame, 'nightValue', 'Ночь T2 (для воды и газа 0)', '0')
        self.field(frame, 'readingDate', 'Дата и время · ГГГГ-ММ-ДД ЧЧ:ММ', self.app.energy.clock().strftime('%Y-%m-%d %H:%M'))
        hint = tk.StringVar()
        ttk.Label(frame, textvariable=hint, wraplength=470, style='Muted.TLabel').pack(anchor='w', pady=(12,0))
        def update_hint(*_):
            meter = options[self.dialogFields['meter'].get()]
            previous = self.app.readings.findLastByMeter(meter.id)
            hint.set(f'Предыдущие: день {previous.dayValue}, ночь {previous.nightValue}; {previous.readingDate:%d.%m.%Y %H:%M}.' if previous else 'Первый ввод задаст начальные показания. Начисления появятся после следующего ввода.')
        self.dialogFields['meter'].trace_add('write', update_hint)
        update_hint()
        def submit():
            def action():
                v = {k: x.get() for k,x in self.dialogFields.items()}
                try:
                    at = datetime.strptime(v['readingDate'], '%Y-%m-%d %H:%M')
                except ValueError:
                    raise DomainError('Дата должна иметь формат ГГГГ-ММ-ДД ЧЧ:ММ.', ('readingDate',)) from None
                meter = options[v['meter']]
                self.energyUseCase.addReading(meter.id, MeterReading(0, meter.id, number(v['dayValue'], 'dayValue'), number(v['nightValue'], 'nightValue'), at))
                return True
            if self.runAction(action, close=True, refresh='dashboard', success='Показания сохранены.') is not None:
                self.energyUseCase.checkLimitAndNotify(self.app.session.user.id)
        self.dialogButtons(frame, submit)

    def addMeterDialog(self):
        frame = self.openDialog('Добавить счётчик')
        self.field(frame, 'serialNumber', 'Заводской номер')
        self.field(frame, 'energyType', 'Ресурс', EnergyType.ELECTRICITY.label, [x.label for x in EnergyType], True)
        def submit():
            self.runAction(lambda: self.energyUseCase.addMeter(self.dialogFields['serialNumber'].get(), next(x for x in EnergyType if x.label == self.dialogFields['energyType'].get())), 'Счётчик добавлен.', 'dashboard', True)
        self.dialogButtons(frame, submit)

    def limitDialog(self):
        frame = self.openDialog('Месячный лимит потребления')
        self.field(frame, 'energyType', 'Ресурс', EnergyType.ELECTRICITY.label, [x.label for x in EnergyType], True)
        self.field(frame, 'monthlyLimitValue', 'Лимит в единицах ресурса · кВт·ч или м³')
        def submit():
            def action():
                self.energyUseCase.setLimit(next(x for x in EnergyType if x.label == self.dialogFields['energyType'].get()), self.dialogFields['monthlyLimitValue'].get())
                return True
            if self.runAction(action, 'Лимит сохранён.', 'dashboard', True):
                self.energyUseCase.checkLimitAndNotify(self.app.session.user.id)
        self.dialogButtons(frame, submit)

    def applianceScreen(self):
        head = self.heading('Мои электроприборы')
        self.button(head, 'Добавить прибор', self.handleAddAppliance, 'appliance.add', True).pack(side='right')
        user = self.app.session.user
        appliances = self.app.appliances.findByResident(user.id)
        self.table(self.body, [('name','Прибор',270), ('power','Мощность, Вт',150), ('resource','Ресурс',150)], [(a.id,[a.name, fmt(a.powerWatts), a.energyType.label]) for a in appliances], 'appliances.table')
        if not appliances:
            self.label(self.body, 'Добавьте электроприбор, чтобы оценить суммарную мощность.', 'Muted.TLabel')
        self.button(self.body, 'Удалить выбранный прибор', lambda: self.runAction(lambda: self.confirmDeleteAppliance()), 'appliance.remove').pack(anchor='w', pady=(0,20))
        power = self.applianceUseCase.estimateConsumption(user.id)
        self.label(self.body, f'Суммарная пиковая мощность: {fmt(power)} кВт', 'Sub.TLabel')
        self.label(self.body, f'За 1 час одновременной работы на полной мощности: {fmt(power)} кВт·ч.\nФактическое потребление определяется по счётчику.', 'Muted.TLabel')
        self.button(self.body, 'Настроить лимит', self.limitDialog, 'limit.edit').pack(anchor='w', pady=10)

    def handleAddAppliance(self):
        frame = self.openDialog('Добавить электроприбор')
        self.field(frame, 'name', 'Название')
        self.field(frame, 'powerWatts', 'Мощность, Вт')
        def submit():
            self.runAction(lambda: self.applianceUseCase.addAppliance(Appliance(0, self.app.session.user.id, self.dialogFields['name'].get(), number(self.dialogFields['powerWatts'].get(), 'powerWatts', True))), 'Прибор добавлен.', 'appliances', True)
        self.dialogButtons(frame, submit)

    def confirmDeleteAppliance(self):
        id = self.selected('appliances.table')
        frame = self.openDialog('Удалить выбранный прибор?')
        self.label(frame, 'Действие удалит запись прибора. История показаний сохранится.')
        def submit():
            self.runAction(lambda: self.applianceUseCase.removeAppliance(id), 'Прибор удалён.', 'appliances', True)
        self.dialogButtons(frame, submit, 'Удалить')
        return True

    def analyticsScreen(self):
        head = self.heading('Аналитика и отчёты')
        self.button(head, 'Экспорт PDF / Excel', self.handleExportReport, 'report.export').pack(side='right')
        filters = ttk.Frame(self.body)
        filters.pack(fill='x', pady=(0,16))
        start, end = month_range(self.app.energy.clock())
        self.startValue, self.endValue = tk.StringVar(value=start.strftime('%Y-%m-%d')), tk.StringVar(value=end.strftime('%Y-%m-%d'))
        self.resourceValue = tk.StringVar(value='Все ресурсы')
        for label, var in [('С даты (включая)', self.startValue), ('До даты (не включая)', self.endValue)]:
            col = ttk.Frame(filters)
            col.pack(side='left', padx=(0,12))
            ttk.Label(col, text=label).pack(anchor='w')
            ttk.Entry(col, textvariable=var, width=17).pack(pady=(5,0))
        col = ttk.Frame(filters)
        col.pack(side='left')
        ttk.Label(col, text='Ресурс').pack(anchor='w')
        ttk.Combobox(col, textvariable=self.resourceValue, values=['Все ресурсы', *[x.label for x in EnergyType]], state='readonly', width=19).pack(pady=(5,0))
        self.button(self.body, 'Сформировать отчёт', lambda: self.runAction(self.buildReports), 'report.build', True).pack(anchor='w', pady=(0,20))
        self.reportFrame = ttk.Frame(self.body)
        self.reportFrame.pack(fill='both', expand=True)
        self.runAction(self.buildReports)

    def buildReports(self):
        self.reports = []
        try:
            start, end = datetime.strptime(self.startValue.get(), '%Y-%m-%d'), datetime.strptime(self.endValue.get(), '%Y-%m-%d')
        except ValueError:
            raise DomainError('Введите даты в формате ГГГГ-ММ-ДД.') from None
        if start >= end:
            raise DomainError('Начало периода должно быть раньше конца.')
        for w in self.reportFrame.winfo_children():
            w.destroy()
        meters = [m for m in self.app.meters.findByResident(self.app.session.user.id) if self.resourceValue.get() in ('Все ресурсы', m.energyType.label)]
        rows = []
        for meter in meters:
            report = self.analyticsUseCase.buildReport(meter.id, start, end)
            self.reports.append(report)
            comparison = 'Нет базы сравнения' if report.comparisonPrevPeriod is None else f'{report.comparisonPrevPeriod:+.1f}%'
            rows.append((meter.id, [meter.serialNumber, meter.energyType.label, fmt(report.totalDay+report.totalNight)+' '+meter.energyType.unit, fmt(report.averageDaily), comparison, fmt(report.totalCost)]))
        self.table(self.reportFrame, [('meter','Счётчик',100), ('resource','Ресурс',120), ('total','Расход',110), ('average','Среднее / день',100), ('compare','К прошлому периоду',135), ('cost','BYN',80)], rows, 'report.table', 4)
        all_rows = [r for report in self.reports for r in report.rows]
        self.chart(self.reportFrame, all_rows, 'Стоимость интервалов по датам ввода · BYN', 'cost')
        details = []
        for report in self.reports:
            m = self.app.meters.findById(report.meterId)
            for i,r in enumerate(report.rows):
                details.append((f'{m.id}-{i}', [r['date'].strftime('%d.%m.%Y'), m.serialNumber, fmt(r['day']), fmt(r['night']), fmt(r['cost'])]))
        self.table(self.reportFrame, [('date','Дата',110), ('meter','Счётчик',140), ('day','День / расход',120), ('night','Ночь / расход',100), ('cost','BYN',100)], details, 'history.table', 5)
        self.label(self.reportFrame, 'Среднее: расход за выбранный период / число дней периода. Сравнение с предшествующим периодом той же длины. Пиковые часы без телеметрии не определяются.', 'Muted.TLabel', wraplength=780)
        if not all_rows:
            self.label(self.reportFrame, 'За этот период нет завершённых интервалов расхода. Выберите другой период или внесите показания.', 'Muted.TLabel', wraplength=780)
        if self.reports:
            self.presenter.showReport(self.reports[0])
        return True

    def handleExportReport(self):
        def action():
            self.buildReports()
            if not self.reports:
                raise DomainError('Добавьте счётчик для формирования отчёта.')
            path = filedialog.asksaveasfilename(parent=self.root, title='Сохранить отчёт', defaultextension='.pdf', initialfile='Потребление', filetypes=[('PDF','*.pdf'), ('Excel','*.xlsx'), ('CSV','*.csv')])
            if path:
                export_report(path, self.reports, self.app.meters)
                self.status.set('Отчёт сохранён: '+path)
            return True
        return self.runAction(action)

    def tariffScreen(self):
        self.heading('Каталог доступных тарифов')
        user = self.app.session.user
        rows = []
        for t in self.tariffUseCase.listActive():
            current = self.app.tariffs.selected(user.id, t.energyType)
            rows.append((t.id, [t.name, t.energyType.label, str(t.dayRate), str(t.nightRate), 'Текущий' if current and current.id == t.id else 'Доступен']))
        self.table(self.body, [('name','Тариф',220), ('resource','Ресурс',120), ('day','День, BYN',90), ('night','Ночь, BYN',90), ('state','Статус',100)], rows, 'tariffs.table')
        if not rows:
            self.label(self.body, 'Администратор ещё не добавил тарифы.', 'Muted.TLabel')
        self.button(self.body, 'Выбрать тариф и отправить заявку', lambda: self.runAction(self.confirmTariffChange), 'tariff.request', True).pack(anchor='w', pady=(0,20))
        self.label(self.body, 'История заявок', 'Sub.TLabel')
        statuses = {'PENDING':'Ожидает', 'APPROVED':'Одобрена', 'REJECTED':'Отклонена'}
        self.table(self.body, [('name','Желаемый тариф',260), ('date','Дата заявки',180), ('state','Решение',150)], [(r['id'], [r['name'], datetime.fromisoformat(r['created_at']).strftime('%d.%m.%Y %H:%M'), statuses[r['status']]]) for r in self.app.requests.history(user.id)], 'requests.history', 4)
        self.label(self.body, 'Новый тариф применяется после одобрения администратором. Ставки указаны за кВт·ч электричества или м³ воды и газа.', 'Muted.TLabel', wraplength=780)

    def confirmTariffChange(self):
        id = self.selected('tariffs.table')
        t = self.app.tariffs.findById(id)
        frame = self.openDialog('Подтверждение смены тарифа')
        self.label(frame, 'Отправить заявку на тариф «'+t.name+'»?', wraplength=470)
        self.label(frame, 'Тариф изменится после рассмотрения администратором.', 'Muted.TLabel')
        self.dialogButtons(frame, lambda: self.runAction(lambda: self.tariffUseCase.requestChange(id), 'Заявка отправлена.', 'tariffs', True), 'Подтвердить')
        return True

    def requestsScreen(self):
        self.heading('Входящие заявки на смену тарифа')
        rows = []
        for request in self.app.requests.pending():
            user = self.app.users.findById(request.residentId)
            t = self.app.tariffs.findById(request.tariffId)
            current = self.app.tariffs.selected(user.id, t.energyType)
            rows.append((request.id, ['Кв. '+user.apartmentNumber, t.energyType.label, current.name if current else 'Не выбран', t.name]))
        self.table(self.body, [('apartment','Квартира',100), ('resource','Ресурс',120), ('current','Текущий тариф',210), ('next','Желаемый тариф',210)], rows, 'requests.table')
        if not rows:
            self.label(self.body, 'Новых заявок нет. Заявки жильцов появятся здесь после отправки.', 'Muted.TLabel')
        buttons = ttk.Frame(self.body)
        buttons.pack(fill='x')
        for approve, text in [(True,'Одобрить'), (False,'Отклонить')]:
            self.button(buttons, text, lambda approve=approve: self.runAction(lambda: self.tariffUseCase.decideRequest(self.selected('requests.table'), approve), 'Решение сохранено.', 'requests'), 'request.approve' if approve else 'request.reject', approve).pack(side='left', padx=(0,12))
        self.button(buttons, 'Обновить', lambda: self.navigate('requests'), 'requests.refresh').pack(side='left')

    def tariffAdminScreen(self):
        head = self.heading('Справочник тарифов')
        self.button(head, 'Добавить тариф', lambda: self.handleTariffEdit(None), 'tariff.add', True).pack(side='right')
        self.table(self.body, [('name','Название',220), ('resource','Ресурс',130), ('day','День, BYN',100), ('night','Ночь, BYN',100), ('active','Активен',90)], [(t.id,[t.name,t.energyType.label,str(t.dayRate),str(t.nightRate),'Да' if t.isActive else 'Нет']) for t in self.app.tariffs.findAll()], 'tariffs.admin')
        self.button(self.body, 'Изменить выбранный тариф', lambda: self.runAction(lambda: self.handleTariffEdit(self.selected('tariffs.admin'))), 'tariff.edit').pack(anchor='w')
        self.label(self.body, 'Деактивация скрывает тариф из каталога. Текущие назначения продолжают действовать; старые начисления сохраняются.', 'Muted.TLabel', wraplength=780)

    def handleTariffEdit(self, tariffId=None):
        t = self.app.tariffs.findById(tariffId) if tariffId else None
        frame = self.openDialog('Изменить тариф' if t else 'Добавить тариф')
        self.field(frame, 'name', 'Название', t.name if t else '')
        self.field(frame, 'energyType', 'Ресурс', t.energyType.label if t else EnergyType.ELECTRICITY.label, [x.label for x in EnergyType], True)
        if t:
            self.fields['energyType'].configure(state='disabled')
        self.field(frame, 'dayRate', 'Дневная ставка, BYN за единицу', t.dayRate if t else '')
        self.field(frame, 'nightRate', 'Ночная ставка, BYN за единицу', t.nightRate if t else '')
        self.activeValue = tk.BooleanVar(value=t.isActive if t else True)
        ttk.Checkbutton(frame, text='Активный тариф', variable=self.activeValue).pack(anchor='w', pady=12)
        def submit():
            def action():
                tariff = Tariff(t.id if t else 0, self.dialogFields['name'].get(), next(x for x in EnergyType if x.label == self.dialogFields['energyType'].get()), number(self.dialogFields['dayRate'].get(), 'dayRate'), number(self.dialogFields['nightRate'].get(), 'nightRate'), self.activeValue.get())
                return self.tariffUseCase.updateTariff(tariff) if t else self.tariffUseCase.createTariff(tariff)
            self.runAction(action, 'Тариф сохранён.', 'tariff_admin', True)
        self.dialogButtons(frame, submit)
        return True

    def statisticsScreen(self):
        self.app.session.require(Role.ADMINISTRATOR)
        self.heading('Сводная статистика по дому')
        residents = self.app.users.residents()
        self.label(self.body, f'Зарегистрировано жильцов: {len(residents)} · квартир: {len({u.apartmentNumber for u in residents})}', 'Sub.TLabel')
        rows = []
        for energyType in EnergyType:
            total = sum((self.energyUseCase.consumption(u.id, energyType) for u in residents), Decimal(0))
            exceeded = sum(1 for u in residents if (limit := self.app.limits.find(u.id, energyType)) and limit.isExceeded(self.energyUseCase.consumption(u.id, energyType)))
            rows.append((energyType.value, [energyType.label, fmt(total)+' '+energyType.unit, exceeded]))
        self.table(self.body, [('resource','Ресурс',220), ('total','Расход за месяц',230), ('exceeded','Жильцов с перерасходом',220)], rows, 'stats.table', 4)
        cost = sum((self.energyUseCase.calculateMonthlyCost(u.id) for u in residents), Decimal(0))
        self.label(self.body, f'Начисления по дому за месяц: {fmt(cost)} BYN', 'Sub.TLabel')
        end = self.app.energy.clock()
        month_start, _ = month_range(end)
        start = month_start
        for _ in range(5):
            start = (start-timedelta(days=1)).replace(day=1)
        grouped = {}
        for user in residents:
            for meter in self.app.meters.findByResident(user.id):
                if meter.energyType != EnergyType.ELECTRICITY:
                    continue
                for row in self.app.readings.intervals(meter.id, start, month_range(end)[1]):
                    key = row['date'].replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                    grouped[key] = grouped.get(key, Decimal(0)) + row['day']+row['night']
        self.chart(self.body, [{'date':d,'day':v,'night':Decimal(0)} for d,v in grouped.items()], 'Расход электричества по месяцам · кВт·ч')
        self.label(self.body, 'Сводные показатели не содержат ФИО и email жильцов. Ресурсы с разными единицами измерения не суммируются.', 'Muted.TLabel', wraplength=780)
        self.button(self.body, 'Обновить статистику', lambda: self.navigate('statistics'), 'stats.refresh').pack(anchor='w')

    def close(self):
        self.closeDialog()
        self.app.notifier.removeObserver(self.presenter)
        self.app.session.logout()
        self.app.db.close()
        self.root.destroy()
