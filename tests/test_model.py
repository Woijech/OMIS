import inspect
import tempfile
import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from energy_accounting.bootstrap import Application
from energy_accounting.domain import (Appliance, DomainError, EnergyType, MeterReading, Resident, Role, Tariff, User, number)
from energy_accounting.ports import IObserver
from energy_accounting.use_cases import previous_period_start


class Capture(IObserver):
    def __init__(self): self.messages = []
    def update(self, message, userId): self.messages.append((message, userId))


class CalendarTest(unittest.TestCase):
    def test_comparison_uses_full_previous_calendar_period(self):
        for start, end, expected in (
            (datetime(2026, 3, 1), datetime(2026, 4, 1), datetime(2026, 2, 1)),
            (datetime(2024, 1, 1), datetime(2025, 1, 1), datetime(2023, 1, 1)),
            (datetime(2026, 3, 9), datetime(2026, 3, 16), datetime(2026, 3, 2)),
        ):
            self.assertEqual(previous_period_start(start, end), expected)


class ModelContractTest(unittest.TestCase):
    def test_plantuml_types_and_members(self):
        import re

        from energy_accounting import domain, ports, storage, use_cases
        from web import controller, views

        source = (Path(__file__).resolve().parents[1] / 'docs/source/base_model.puml').read_text(encoding='utf-8')
        modules = (domain, ports, storage, use_cases, controller, views)
        classes = {}
        current = None
        for line in source.splitlines():
            declaration = re.match(r'^\s*(?:abstract class|class|interface|enum)\s+(\w+)', line)
            if declaration:
                current = declaration[1]
                classes[current] = ([], [])
            elif line.strip() == '}':
                current = None
            elif current:
                method = re.search(r'\+\s*(\w+)\(', line)
                field = re.match(r'^\s*[#-]?\s*(\w+)\s*:', line)
                if method:
                    classes[current][0].append(method[1])
                elif field:
                    classes[current][1].append(field[1])

        self.assertEqual(len(classes), 33)
        self.assertEqual(sum(len(methods) for methods, _ in classes.values()), 42)
        self.assertEqual(sum(len(fields) for _, fields in classes.values()), 51)
        for name, (methods, fields) in classes.items():
            with self.subTest(type=name):
                cls = next((getattr(module, name) for module in modules if hasattr(module, name)), None)
                self.assertTrue(inspect.isclass(cls), name)
                for method in methods:
                    self.assertTrue(callable(getattr(cls, method, None)), f'{name}.{method}')
                declaration = inspect.getsource(cls)
                for field in fields:
                    self.assertRegex(declaration, rf'\b{field}\b', f'{name}.{field}')


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'test.sqlite3'
        self.now = datetime(2026, 11, 22, 12)
        self.app = Application(self.path, lambda: self.now)
        self.admin = self.app.createAdmin('admin@example.com', 'Password123')
        self.user = Resident(0, 'Жилец', 'one@example.com', '', Role.RESIDENT, '42')
        self.app.auth.register(self.user, 'Password123')
        self.other = Resident(0, 'Другой жилец', 'two@example.com', '', Role.RESIDENT, '15')
        self.app.auth.register(self.other, 'Password123')
        self.adminLogin()
        self.tariff = Tariff(0, 'День/ночь', EnergyType.ELECTRICITY, Decimal('.18'), Decimal('.12'))
        self.app.tariff.createTariff(self.tariff)
        self.residentLogin()
        self.app.tariff.requestChange(self.tariff.id)
        self.adminLogin()
        self.app.tariff.decideRequest(self.app.requests.pending()[0].id, True)
        self.residentLogin()
        self.meter = self.app.energy.addMeter('TEST-42', EnergyType.ELECTRICITY)

    def tearDown(self):
        self.app.db.close()
        self.temp.cleanup()

    def adminLogin(self): self.app.auth.login('admin@example.com', 'Password123')
    def residentLogin(self): self.app.auth.login('one@example.com', 'Password123')

    def reading(self, day, night, date):
        return MeterReading(0, self.meter.id, Decimal(str(day)), Decimal(str(night)), date)

    def add(self, day, night, date):
        return self.app.energy.addReading(self.meter.id, self.reading(day, night, date))

    def test_credentials_and_hash(self):
        self.assertNotIn('Password123', self.app.users.findByEmail('ONE@EXAMPLE.COM').passwordHash)
        self.assertTrue(self.app.hasher.matches('Password123', self.user.passwordHash))
        self.assertFalse(self.app.hasher.matches('wrong', self.user.passwordHash))
        with self.assertRaises(DomainError): self.app.auth.login(self.user.email, 'wrong')
        with self.assertRaises(DomainError): self.app.auth.register(Resident(0, 'Повтор', self.user.email, '', Role.RESIDENT, '1'), 'Password123')
        with self.assertRaises(TypeError): User(0, '', '', '', Role.RESIDENT)

    def test_access_control(self):
        self.app.auth.login(self.other.email, 'Password123')
        with self.assertRaises(DomainError): self.add(10, 0, self.now)
        with self.assertRaises(DomainError): self.app.energy.calculateMonthlyCost(self.user.id)
        with self.assertRaises(DomainError): self.app.analytics.buildReport(self.meter.id, datetime(2026, 11, 1), self.now)
        with self.assertRaises(DomainError): self.app.tariff.createTariff(Tariff(0, 'Bad', EnergyType.GAS, Decimal(1), Decimal(1)))
        self.app.session.logout()
        with self.assertRaises(DomainError): self.app.tariff.listActive()

    def test_baseline_cost_and_report(self):
        self.add(1000, 200, datetime(2026, 10, 31))
        self.assertEqual(self.app.energy.calculateMonthlyCost(self.user.id), 0)
        self.add(1100, 250, datetime(2026, 11, 10))
        self.assertEqual(self.app.energy.calculateMonthlyCost(self.user.id), Decimal('24.00'))
        report = self.app.analytics.buildReport(self.meter.id, datetime(2026, 11, 1), datetime(2026, 12, 1))
        self.assertEqual(report.totalDay, 100)
        self.assertEqual(report.totalNight, 50)
        self.assertEqual(report.averageDaily, 5)
        self.assertIsNone(report.comparisonPrevPeriod)
        self.assertEqual(report.peakHours, [])

    def test_validation(self):
        self.add(1000, 200, datetime(2026, 11, 1))
        invalid = [(999, 200, datetime(2026, 11, 2)), (1001, 199, datetime(2026, 11, 2)),
                   (1001, 200, datetime(2026, 11, 1)), (1001, 200, self.now+timedelta(days=1)),
                   (Decimal('NaN'), 200, self.now), (Decimal('Infinity'), 200, self.now),
                   (-1, 200, self.now), (100000, 200, datetime(2026, 11, 2))]
        for day, night, date in invalid:
            with self.subTest(day=day, night=night, date=date):
                with self.assertRaises(DomainError): self.add(day, night, date)
        self.assertEqual(len(self.app.readings.all(self.meter.id)), 1)

    def test_spike_against_historical_rate(self):
        self.add(1000, 200, datetime(2026, 11, 1))
        self.add(1010, 200, datetime(2026, 11, 2))
        with self.assertRaises(DomainError): self.add(1111, 200, datetime(2026, 11, 3))
        self.add(1110, 200, datetime(2026, 11, 12))

    def test_limit_and_observer(self):
        observer = Capture()
        self.app.notifier.registerObserver(observer)
        self.app.notifier.registerObserver(observer)
        self.app.energy.setLimit(EnergyType.ELECTRICITY, 10)
        self.add(0, 0, datetime(2026, 11, 1))
        self.add(10, 0, datetime(2026, 11, 2))
        self.assertFalse(self.app.energy.checkLimitAndNotify(self.user.id))
        self.add(11, 0, datetime(2026, 11, 3))
        self.assertEqual(len(observer.messages), 1)
        self.app.notifier.removeObserver(observer)
        self.app.energy.checkLimitAndNotify(self.user.id)
        self.assertEqual(len(observer.messages), 1)

    def test_tariff_history_not_repriced(self):
        self.add(100, 0, datetime(2026, 11, 1))
        self.add(200, 0, datetime(2026, 11, 10))
        self.adminLogin()
        self.tariff.dayRate = Decimal('.50')
        self.app.tariff.updateTariff(self.tariff)
        self.residentLogin()
        self.add(300, 0, datetime(2026, 11, 20))
        self.assertEqual(self.app.energy.calculateMonthlyCost(self.user.id), Decimal('68.00'))

    def test_requests_duplicate_reject_and_inactive(self):
        self.adminLogin()
        t = Tariff(0, 'Новый', EnergyType.ELECTRICITY, Decimal(1), Decimal(1))
        self.app.tariff.createTariff(t)
        self.residentLogin()
        self.app.tariff.requestChange(t.id)
        with self.assertRaises(DomainError): self.app.tariff.requestChange(t.id)
        self.adminLogin()
        req = self.app.requests.pending()[0]
        self.app.tariff.decideRequest(req.id, False)
        self.assertEqual(self.app.tariffs.selected(self.user.id, EnergyType.ELECTRICITY).id, self.tariff.id)
        with self.assertRaises(DomainError): self.app.tariff.decideRequest(req.id, True)
        self.residentLogin()
        self.app.tariff.requestChange(t.id)
        self.adminLogin()
        t.isActive = False
        self.app.tariff.updateTariff(t)
        with self.assertRaises(DomainError): self.app.tariff.decideRequest(self.app.requests.pending()[0].id, True)

    def test_appliances_and_persistence(self):
        a = Appliance(0, self.user.id, 'ПК', Decimal(600))
        self.app.appliance.addAppliance(a)
        self.assertEqual(self.app.appliance.estimateConsumption(self.user.id), Decimal('.6'))
        self.app.db.close()
        self.app = Application(self.path, lambda: self.now)
        self.residentLogin()
        self.assertEqual(self.app.appliance.estimateConsumption(self.user.id), Decimal('.6'))
        self.app.appliance.removeAppliance(a.id)
        self.assertEqual(self.app.appliance.estimateConsumption(self.user.id), 0)

    def test_water_gas_and_tariff_absence(self):
        for typ in (EnergyType.COLD_WATER, EnergyType.HOT_WATER, EnergyType.GAS):
            m = self.app.energy.addMeter('TEST-'+typ.value, typ)
            r = MeterReading(0, m.id, Decimal(1), Decimal(0), self.now)
            with self.assertRaises(DomainError): self.app.energy.addReading(m.id, r)
            self.adminLogin()
            t = Tariff(0, typ.label, typ, Decimal('1.5'), Decimal('1.5'))
            self.app.tariff.createTariff(t)
            self.residentLogin()
            self.app.tariff.requestChange(t.id)
            self.adminLogin()
            self.app.tariff.decideRequest(self.app.requests.pending()[0].id, True)
            self.residentLogin()
            self.app.energy.addReading(m.id, r)
            with self.assertRaises(DomainError):
                self.app.energy.addReading(m.id, MeterReading(0, m.id, Decimal(2), Decimal(1), self.now+timedelta(seconds=1)))

    def test_number_boundaries(self):
        self.assertEqual(number('1,25'), Decimal('1.25'))
        for s in ['NaN', 'Infinity', '-1', '', 'text', '0.0000001']:
            with self.subTest(value=s):
                with self.assertRaises(DomainError): number(s)

    def test_average_and_previous_period(self):
        self.add(0, 0, datetime(2026, 9, 30))
        self.add(100, 0, datetime(2026, 10, 15))
        self.add(300, 0, datetime(2026, 11, 15))
        report = self.app.analytics.buildReport(self.meter.id, datetime(2026, 11, 1), datetime(2026, 12, 1))
        self.assertEqual(report.comparisonPrevPeriod, Decimal(100))
        self.assertEqual(self.app.energy.averageConsumption(self.meter.id, 'month'), Decimal(200)/30)
        self.assertEqual(self.app.energy.averageConsumption(self.meter.id, 'week'), 0)
        with self.assertRaises(DomainError): self.app.energy.averageConsumption(self.meter.id, 'bad')

    def test_zero_history_uses_last_nonzero_interval(self):
        self.add(0, 0, datetime(2026, 11, 1))
        self.add(10, 0, datetime(2026, 11, 2))
        self.add(10, 0, datetime(2026, 11, 3))
        with self.assertRaises(DomainError): self.add(111, 0, datetime(2026, 11, 4))


if __name__ == '__main__': unittest.main()
