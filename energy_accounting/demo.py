from datetime import timedelta
from decimal import Decimal

from .domain import Appliance, DomainError, EnergyType, MeterReading, Resident, Role, Tariff
from .use_cases import month_range


def seed_demo(system):
    if system.db.connection.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
        seed_current_month(system)
        seed_sample_resident(system)
        return
    system.createAdmin('admin@demo.local', 'AdminDemo2026!')
    user = Resident(0, 'Иванов Иван Иванович', 'resident@demo.local', '', Role.RESIDENT, '42')
    system.auth.register(user, 'ResidentDemo2026!')
    system.auth.login('admin@demo.local', 'AdminDemo2026!')
    for energyType in EnergyType:
        t = Tariff(0, 'Учебный базовый / ' + energyType.label, energyType,
                   Decimal('.24') if energyType == EnergyType.ELECTRICITY else Decimal('1.5'),
                   Decimal('.24') if energyType == EnergyType.ELECTRICITY else Decimal('1.5'))
        system.tariff.createTariff(t)
    system.tariff.createTariff(Tariff(0, 'Учебный двухзонный', EnergyType.ELECTRICITY, Decimal('.18'), Decimal('.12')))
    system.auth.login(user.email, 'ResidentDemo2026!')
    start, _ = month_range(system.energy.clock())
    for t in system.tariff.listActive()[:4]:
        system.tariff.requestChange(t.id)
    system.auth.login('admin@demo.local', 'AdminDemo2026!')
    for request in system.requests.pending():
        system.tariff.decideRequest(request.id, True)
    system.auth.login(user.email, 'ResidentDemo2026!')
    for i, energyType in enumerate(EnergyType):
        meter = system.energy.addMeter('DEMO-' + energyType.value, energyType)
        baseline = start - timedelta(days=2)
        system.energy.addReading(meter.id, MeterReading(0, meter.id, Decimal(1000), Decimal(200 if i == 0 else 0), baseline))
        for day in (1, 5, 10, 15, 20):
            at = start + timedelta(days=day)
            if at > system.energy.clock():
                continue
            system.energy.addReading(meter.id, MeterReading(0, meter.id, Decimal(1000+day*(12 if i == 0 else 1)), Decimal(200+day*3 if i == 0 else 0), at))
        system.energy.setLimit(energyType, 200 if i == 0 else 50)
    for name, power in [('Холодильник (демо)', '350'), ('Стиральная машина (демо)', '2000'), ('ПК и монитор (демо)', '600')]:
        system.appliance.addAppliance(Appliance(0, user.id, name, Decimal(power)))
    dual = next(t for t in system.tariff.listActive() if t.energyType == EnergyType.ELECTRICITY and t.dayRate != t.nightRate)
    system.tariff.requestChange(dual.id)
    other = Resident(0, 'Петров Петр Петрович', 'petrov@demo.local', '', Role.RESIDENT, '15')
    system.auth.register(other, 'PetrovDemo2026!')
    system.auth.login(other.email, 'PetrovDemo2026!')
    system.tariff.requestChange(dual.id)
    system.auth.login('admin@demo.local', 'AdminDemo2026!')
    system.tariff.decideRequest(next(r.id for r in system.requests.pending() if r.residentId == other.id), True)
    for name, power in [('Холодильник LG', 350), ('Стиральная машина', 2000), ('ПК / Монитор', 600)]:
        system.appliance.saveCatalogItem(0, name, power)
    system.auth.login(other.email, 'PetrovDemo2026!')
    basic = next(t for t in system.tariff.listActive() if t.energyType == EnergyType.ELECTRICITY and t.dayRate == t.nightRate)
    system.tariff.requestChange(basic.id)
    system.session.logout()
    seed_sample_resident(system)

def seed_current_month(system):
    user = system.users.findByEmail('resident@demo.local')
    if user is None:
        return
    system.auth.login(user.email, 'ResidentDemo2026!')
    try:
        refresh_readings(system, user, {
            EnergyType.ELECTRICITY: (Decimal(80), Decimal(20)),
            EnergyType.COLD_WATER: (Decimal(5), Decimal(0)),
            EnergyType.HOT_WATER: (Decimal(4), Decimal(0)),
            EnergyType.GAS: (Decimal(3), Decimal(0)),
        })
    finally:
        system.session.logout()

def refresh_readings(system, user, increments):
    now = system.energy.clock().replace(hour=0, minute=0, second=0, microsecond=0)
    month_start, _ = month_range(now)
    for meter in system.meters.findByResident(user.id):
        if not (meter.serialNumber.startswith('DEMO-') or meter.serialNumber in ('77492','77493','77494','77495')):
            continue
        last = system.readings.findLastByMeter(meter.id)
        if last is None or last.readingDate >= month_start or not system.tariffs.selected(user.id, meter.energyType):
            continue
        day_delta, night_delta = increments[meter.energyType]
        try:
            system.energy.addReading(meter.id, MeterReading(0, meter.id,
                last.dayValue + day_delta, last.nightValue + night_delta, now))
        except DomainError:
            # Пользовательские показания могут изменить допустимый расход.
            continue

def seed_sample_resident(system):
    email, password = 'mock@demo.local', 'MockResident2026!'
    admin_email, admin_password = 'admin@demo.local', 'AdminDemo2026!'
    if not system.users.findByEmail(admin_email):
        return

    user = system.users.findByEmail(email)
    if user is not None and system.meters.findByResident(user.id):
        system.auth.login(email, password)
        try:
            refresh_readings(system, user, {
                EnergyType.ELECTRICITY: (Decimal(400), Decimal('218.75')),
                EnergyType.COLD_WATER: (Decimal('7.5'), Decimal(0)),
                EnergyType.HOT_WATER: (Decimal(6), Decimal(0)),
                EnergyType.GAS: (Decimal(4), Decimal(0)),
            })
        finally:
            system.session.logout()
        return
    if user is None:
        user = Resident(0, 'Иванов Иван Иванович', email, '', Role.RESIDENT, '42')
        system.auth.register(user, password)

    active = system.tariffs.findAllActive()
    for energyType in EnergyType:
        choices = [t for t in active if t.energyType == energyType]
        if not choices:
            continue
        tariff = max(choices, key=lambda t: t.nightRate != t.dayRate) if energyType == EnergyType.ELECTRICITY else choices[0]
        selected = system.tariffs.selected(user.id, energyType)
        if selected and selected.id == tariff.id:
            continue
        request = next((r for r in system.requests.pending()
                        if r.residentId == user.id and r.tariffId == tariff.id), None)
        if request is None:
            system.auth.login(email, password)
            system.tariff.requestChange(tariff.id)
            request = next(r for r in system.requests.pending()
                           if r.residentId == user.id and r.tariffId == tariff.id)
        system.auth.login(admin_email, admin_password)
        system.tariff.decideRequest(request.id, True)

    system.auth.login(email, password)
    now = system.energy.clock()
    now = now.replace(hour=0, minute=0, second=0, microsecond=0)
    baseline = now - timedelta(days=21)
    readings = {
        EnergyType.ELECTRICITY: (Decimal('4112.5'), Decimal('981.25'), Decimal('4512.5'), Decimal('1200')),
        EnergyType.COLD_WATER: (Decimal('100'), Decimal(0), Decimal('107.5'), Decimal(0)),
        EnergyType.HOT_WATER: (Decimal('80'), Decimal(0), Decimal('86'), Decimal(0)),
        EnergyType.GAS: (Decimal('20'), Decimal(0), Decimal('24'), Decimal(0)),
    }
    serials = ('77492', '77493', '77494', '77495')
    for energyType, serial in zip(EnergyType, serials):
        if system.tariffs.selected(user.id, energyType) is None:
            continue
        meter = next((m for m in system.meters.findByResident(user.id)
                      if m.energyType == energyType), None)
        if meter is None:
            meter = system.energy.addMeter(serial, energyType)
        old_day, old_night, day, night = readings[energyType]
        history = system.readings.all(meter.id)
        if not history:
            system.energy.addReading(meter.id, MeterReading(0, meter.id, old_day, old_night, baseline))
            system.energy.addReading(meter.id, MeterReading(0, meter.id, day, night, now))
        usage = system.energy.consumption(user.id, energyType)
        limit = (usage / Decimal('1.1')).quantize(Decimal('0.000001')) if energyType == EnergyType.ELECTRICITY and usage else Decimal(100)
        system.energy.setLimit(energyType, limit)

    existing = {item.name for item in system.appliances.findByResident(user.id)}
    for name, power in [('Холодильник LG', '350'), ('Стиральная машина', '2000'), ('ПК / Монитор', '600')]:
        if name not in existing:
            system.appliance.addAppliance(Appliance(0, user.id, name, Decimal(power)))
    system.session.logout()
