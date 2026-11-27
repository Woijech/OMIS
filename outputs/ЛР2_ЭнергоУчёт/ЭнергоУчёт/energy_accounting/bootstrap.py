from datetime import datetime, timedelta
from decimal import Decimal

from .domain import Administrator, Appliance, EnergyType, MeterReading, Resident, Role, Tariff
from .storage import (ApplianceRepository, BcryptPasswordHasher, Database, LimitRepository,
                      MeterRepository, ReadingRepository, RequestRepository, TariffRepository, UserRepository)
from .use_cases import (AnalyticsUseCase, AnomalousSpikeValidation, ApplianceUseCase, AuthUseCase,
                        EnergyAccountingUseCase, NegativeValueValidation, NotificationService, Session)
from .use_cases import TariffManagementUseCase, month_range


class Application:
    """Точка сборки зависимостей: <<main>> и <<injector>>."""

    def __init__(self, path='data/energy.sqlite3', clock=datetime.now):
        self.db = Database(path)
        self.session = Session()
        self.users = UserRepository(self.db)
        self.tariffs = TariffRepository(self.db)
        self.meters = MeterRepository(self.db)
        self.readings = ReadingRepository(self.db, self.meters, self.tariffs)
        self.appliances = ApplianceRepository(self.db)
        self.limits = LimitRepository(self.db)
        self.requests = RequestRepository(self.db)
        self.hasher = BcryptPasswordHasher()
        self.notifier = NotificationService()
        self.auth = AuthUseCase(self.users, self.hasher, self.session)
        self.energy = EnergyAccountingUseCase(self.readings, self.tariffs,
            [NegativeValueValidation(), AnomalousSpikeValidation()], self.notifier,
            self.meters, self.limits, self.session, clock)
        self.appliance = ApplianceUseCase(self.appliances, self.session)
        self.analytics = AnalyticsUseCase(self.readings, self.meters, self.session)
        self.tariff = TariffManagementUseCase(self.tariffs, self.notifier, self.session, self.requests, self.users)

    def createAdmin(self, email, password, name='Администратор'):
        if self.users.findByEmail(email):
            raise ValueError('Этот email уже используется.')
        user = Administrator(0, name, email, '', Role.ADMINISTRATOR)
        self.auth.validateCredentials(user, password)
        user.passwordHash = self.hasher.hash(password)
        self.users.save(user)
        return user

    def seedDemo(self):
        if self.db.connection.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
            self.seedMockResident()
            return
        self.createAdmin('admin@demo.local', 'AdminDemo2026!')
        user = Resident(0, 'Демонстрационный жилец', 'resident@demo.local', '', Role.RESIDENT, '42')
        self.auth.register(user, 'ResidentDemo2026!')
        self.auth.login('admin@demo.local', 'AdminDemo2026!')
        for energyType in EnergyType:
            t = Tariff(0, 'Учебный базовый / ' + energyType.label, energyType,
                       Decimal('.24') if energyType == EnergyType.ELECTRICITY else Decimal('1.5'),
                       Decimal('.24') if energyType == EnergyType.ELECTRICITY else Decimal('1.5'))
            self.tariff.createTariff(t)
        self.tariff.createTariff(Tariff(0, 'Учебный двухзонный', EnergyType.ELECTRICITY, Decimal('.18'), Decimal('.12')))
        self.auth.login(user.email, 'ResidentDemo2026!')
        start, _ = month_range(self.energy.clock())
        for t in self.tariff.listActive()[:4]:
            self.tariff.requestChange(t.id)
        self.auth.login('admin@demo.local', 'AdminDemo2026!')
        for request in self.requests.pending():
            self.tariff.decideRequest(request.id, True)
        self.auth.login(user.email, 'ResidentDemo2026!')
        for i, energyType in enumerate(EnergyType):
            meter = self.energy.addMeter('DEMO-' + energyType.value, energyType)
            baseline = start - timedelta(days=2)
            self.energy.addReading(meter.id, MeterReading(0, meter.id, Decimal(1000), Decimal(200 if i == 0 else 0), baseline))
            for day in (1, 5, 10, 15, 20):
                at = start + timedelta(days=day)
                if at > self.energy.clock():
                    continue
                self.energy.addReading(meter.id, MeterReading(0, meter.id, Decimal(1000+day*(12 if i == 0 else 1)), Decimal(200+day*3 if i == 0 else 0), at))
            self.energy.setLimit(energyType, 200 if i == 0 else 50)
        for name, power in [('Холодильник (демо)', '350'), ('Стиральная машина (демо)', '2000'), ('ПК и монитор (демо)', '600')]:
            self.appliance.addAppliance(Appliance(0, user.id, name, Decimal(power)))
        self.tariff.requestChange(5)
        self.session.logout()
        self.seedMockResident()

    def seedMockResident(self):
        """Create an idempotent resident profile populated like the supplied UI examples."""
        email, password = 'mock@demo.local', 'MockResident2026!'
        admin_email, admin_password = 'admin@demo.local', 'AdminDemo2026!'
        if not self.users.findByEmail(admin_email):
            return

        user = self.users.findByEmail(email)
        if user is None:
            user = Resident(0, 'Иванов Иван Иванович', email, '', Role.RESIDENT, '42')
            self.auth.register(user, password)
        elif (user.fullName, user.apartmentNumber) != ('Иванов Иван Иванович', '42'):
            user.fullName, user.apartmentNumber = 'Иванов Иван Иванович', '42'
            self.users.save(user)

        active = self.tariffs.findAllActive()
        for energyType in EnergyType:
            choices = [t for t in active if t.energyType == energyType]
            if not choices:
                continue
            tariff = max(choices, key=lambda t: t.nightRate != t.dayRate) if energyType == EnergyType.ELECTRICITY else choices[0]
            selected = self.tariffs.selected(user.id, energyType)
            if selected and selected.id == tariff.id:
                continue
            request = next((r for r in self.requests.pending()
                            if r.residentId == user.id and r.tariffId == tariff.id), None)
            if request is None:
                self.auth.login(email, password)
                self.tariff.requestChange(tariff.id)
                request = next(r for r in self.requests.pending()
                               if r.residentId == user.id and r.tariffId == tariff.id)
            self.auth.login(admin_email, admin_password)
            self.tariff.decideRequest(request.id, True)

        self.auth.login(email, password)
        now = self.energy.clock()
        baseline = now - timedelta(days=21)
        readings = {
            EnergyType.ELECTRICITY: (Decimal('4012.5'), Decimal('912.5'), Decimal('4512.5'), Decimal('1200')),
            EnergyType.COLD_WATER: (Decimal('100'), Decimal(0), Decimal('100'), Decimal(0)),
            EnergyType.HOT_WATER: (Decimal('80'), Decimal(0), Decimal('80'), Decimal(0)),
            EnergyType.GAS: (Decimal('20'), Decimal(0), Decimal('20'), Decimal(0)),
        }
        serials = ('77492', '77493', '77494', '77495')
        for energyType, serial in zip(EnergyType, serials):
            if self.tariffs.selected(user.id, energyType) is None:
                continue
            meter = next((m for m in self.meters.findByResident(user.id)
                          if m.energyType == energyType), None)
            if meter is None:
                meter = self.energy.addMeter(serial, energyType)
            old_day, old_night, day, night = readings[energyType]
            if not self.readings.all(meter.id):
                self.energy.addReading(meter.id, MeterReading(0, meter.id, old_day, old_night, baseline))
                self.energy.addReading(meter.id, MeterReading(0, meter.id, day, night, now))
            limit = (self.energy.consumption(user.id, energyType) / Decimal('1.1')).quantize(Decimal('0.000001')) if energyType == EnergyType.ELECTRICITY else Decimal(100)
            self.energy.setLimit(energyType, limit)

        existing = {item.name for item in self.appliances.findByResident(user.id)}
        for name, power in [('Холодильник LG', '350'), ('Стиральная машина', '2000'), ('ПК / Монитор', '600')]:
            if name not in existing:
                self.appliance.addAppliance(Appliance(0, user.id, name, Decimal(power)))
        self.session.logout()
