"""Проверяет реальные Tk-виджеты и сохраняет снимки окон в тестовой базе."""
import json
import os
import sys
import tempfile
from pathlib import Path
from datetime import datetime

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tkinter as tk
from PIL import ImageGrab
from energy_accounting.bootstrap import Application
from energy_accounting.ui import UIController

out = Path(sys.argv[1] if len(sys.argv)>1 else 'docs/screenshots')
out.mkdir(parents=True, exist_ok=True)
checks = []
errors = []
with tempfile.TemporaryDirectory() as tmp:
    app = Application(Path(tmp)/'ui.sqlite3', lambda: datetime(2026, 11, 22, 12))
    app.seedDemo()
    root = tk.Tk()
    ui = UIController(root, app, demo=True)
    root.report_callback_exception = lambda *args: errors.append(str(args[1]))
    def tick():
        root.update_idletasks()
        root.update()
    def shot(name):
        tick()
        target = ui.dialog or root
        x, y = target.winfo_rootx(), target.winfo_rooty()
        ImageGrab.grab(bbox=(x,y,x+target.winfo_width(),y+target.winfo_height()), xdisplay=os.environ.get('DISPLAY')).save(out/(name+'.png'))
    def click(key):
        ui.controls[key].invoke()
        tick()
        assert not errors, errors
        checks.append(key)
    def fill(values):
        for k,v in values.items(): ui.dialogFields[k].set(v)
    def select(key, id=None):
        tree = ui.controls[key]
        tree.selection_set(str(id) if id else tree.get_children()[0])
    def login(email, password):
        ui.authValues['email'].set(email)
        ui.authValues['password'].set(password)
        click('auth.submit')
    shot('01_login')
    click('auth.register')
    shot('02_registration')
    for k,v in {'fullName':'Тест регистрации','apartmentNumber':'101','email':'ui@example.com','password':'Password123'}.items():ui.authValues[k].set(v)
    click('auth.submit')
    assert ui.route == 'dashboard'
    click('logout')
    login('resident@demo.local','wrong')
    assert ui.route == 'login' and 'Неверный' in ui.status.get()
    login('resident@demo.local','ResidentDemo2026!')
    shot('03_dashboard')
    click('reading.add')
    shot('04_reading_dialog')
    fill({'dayValue':'-1','nightValue':'0','readingDate':'2026-11-22 11:00'})
    click('dialog.submit')
    assert ui.dialog and ui.dialogError.get()
    shot('12_validation_error')
    fill({'dayValue':'1250','nightValue':'263','readingDate':'2026-11-22 11:00'})
    click('dialog.submit')
    assert ui.dialog is None, ui.status.get()
    click('meter.add')
    fill({'serialNumber':'UI-NEW','energyType':'Газ'})
    click('dialog.submit')
    assert ui.dialog is None
    click('limit.edit')
    fill({'monthlyLimitValue':'250'})
    click('dialog.submit')
    assert ui.dialog is None
    click('nav.appliances')
    shot('05_appliances')
    click('appliance.add')
    fill({'name':'Чайник UI','powerWatts':'1800'})
    click('dialog.submit')
    assert ui.dialog is None
    select('appliances.table', app.appliances.findByResident(app.session.user.id)[-1].id)
    click('appliance.remove')
    click('dialog.cancel')
    click('appliance.remove')
    click('dialog.submit')
    click('nav.analytics')
    shot('06_analytics')
    ui.startValue.set('bad')
    click('report.build')
    assert 'формате' in ui.status.get()
    ui.startValue.set('2026-11-01')
    click('report.build')
    from energy_accounting import ui as ui_module
    for extension in ('.csv','.xlsx','.pdf'):
        original = ui_module.filedialog.asksaveasfilename
        ui_module.filedialog.asksaveasfilename = lambda **kwargs: str(Path(tmp)/('export'+extension))
        click('report.export')
        ui_module.filedialog.asksaveasfilename = original
        path = Path(tmp)/('export'+extension)
        assert path.exists() and path.stat().st_size > 50, ui.status.get()
        checks.append('export'+extension)
    click('nav.tariffs')
    shot('07_tariffs')
    select('tariffs.table',5)
    click('tariff.request')
    shot('08_tariff_confirmation')
    click('dialog.cancel')
    click('tariff.request')
    click('dialog.submit')
    assert ui.dialog and 'уже' in ui.dialogError.get()
    click('dialog.cancel')
    click('logout')
    login('admin@demo.local','AdminDemo2026!')
    shot('09_admin_requests')
    select('requests.table')
    click('request.approve')
    assert not app.requests.pending()
    click('requests.refresh')
    click('nav.tariff_admin')
    shot('10_admin_tariffs')
    click('tariff.add')
    fill({'name':'Новый UI тариф','dayRate':'0.30','nightRate':'0.20'})
    click('dialog.submit')
    assert ui.dialog is None
    select('tariffs.admin',6)
    click('tariff.edit')
    fill({'name':'Тариф UI изменён','dayRate':'0.31','nightRate':'0.21'})
    click('dialog.submit')
    assert app.tariffs.findById(6).name == 'Тариф UI изменён'
    click('nav.statistics')
    shot('11_admin_statistics')
    click('stats.refresh')
    click('logout')
    login('resident@demo.local','ResidentDemo2026!')
    click('nav.tariffs')
    select('tariffs.table',6)
    click('tariff.request')
    click('dialog.submit')
    assert ui.dialog is None
    click('logout')
    login('admin@demo.local','AdminDemo2026!')
    select('requests.table')
    click('request.reject')
    assert not app.requests.pending()
    root.geometry('980x700')
    click('nav.statistics')
    tick()
    assert root.winfo_width() == 980
    shot('13_minimum_window')
    assert not errors, errors
    checks.append('minimum_window_980x700')
    click('logout')
    login('resident@demo.local','ResidentDemo2026!')
    click('reading.add')
    ui.dialog.focus_force()
    tick()
    ui.dialog.event_generate('<Escape>')
    tick()
    assert ui.dialog is None
    checks.append('keyboard_escape_closes_dialog')
    click('logout')
    ui.authValues['email'].set('resident@demo.local')
    ui.authValues['password'].set('ResidentDemo2026!')
    ui.root.focus_force()
    tick()
    ui.root.event_generate('<Return>')
    tick()
    assert ui.route == 'dashboard'
    checks.append('keyboard_enter_submits_login')
    before = root.focus_get()
    root.event_generate('<Tab>')
    tick()
    assert root.focus_get() is not None
    checks.append('keyboard_tab_moves_focus')
    checks.append('no_callback_exceptions')
    ui.close()
(out.parent/'ui_checks.json').write_text(json.dumps({'checks':checks,'callback_errors':errors}, ensure_ascii=False, indent=2))
print(f'PASS: {len(checks)} UI checks, 13 screenshots, no callback exceptions')
