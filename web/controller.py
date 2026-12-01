from datetime import datetime, timedelta

from energy_accounting.domain import Appliance, DomainError, EnergyType, MeterReading, Role, Tariff, number
from energy_accounting.exporting import export_report
from energy_accounting.use_cases import month_range

from .views import DashboardPresenter


class UIController:
    def __init__(self, system):
        self.system = system
        self.authUseCase = system.auth
        self.energyUseCase = system.energy
        self.applianceUseCase = system.appliance
        self.analyticsUseCase = system.analytics
        self.tariffUseCase = system.tariff
        self.presenter = DashboardPresenter(system)
        system.notifier.registerObserver(self.presenter)

    def handleInputReading(self, meter_id, day_value, night_value):
        try:
            meter_id = int(meter_id)
        except ValueError:
            raise DomainError('Выберите счетчик.', ('meterId',)) from None
        reading = MeterReading(0, meter_id, number(day_value, 'dayValue'),
                               number(night_value, 'nightValue'), self.energyUseCase.clock())
        self.energyUseCase.addReading(meter_id, reading)

    def handleAddAppliance(self, name, power):
        user = self.system.session.require(Role.RESIDENT)
        self.applianceUseCase.addAppliance(Appliance(0, user.id, name, number(power, 'powerWatts')))

    def handleTariffEdit(self, key, name, resource, day, night, active):
        self.system.session.require(Role.ADMINISTRATOR)
        if key == 'new':
            existing = None
            try:
                energy_type = EnergyType(resource)
            except ValueError:
                raise DomainError('Выберите корректный ресурс.', ('energyType',)) from None
        else:
            existing = self.system.tariffs.findById(int(key))
            if existing is None:
                raise DomainError('Тариф не найден.')
            energy_type = existing.energyType

        day_rate = number(day, 'dayRate')
        night_rate = number(night.strip() or day_rate, 'nightRate') if energy_type == EnergyType.ELECTRICITY else day_rate
        tariff = Tariff(existing.id if existing else 0, name, energy_type, day_rate, night_rate, active)
        if existing is None:
            self.tariffUseCase.createTariff(tariff)
        else:
            self.tariffUseCase.updateTariff(tariff)
        return tariff

    def report_data(self, query):
        resource = query.get('resource', 'all')
        if resource != 'all' and resource not in {typ.value for typ in EnergyType}:
            raise DomainError('Выберите корректный ресурс.')
        start, end, window = analysis_period(query, self.energyUseCase.clock())
        user = self.system.session.require()
        people = self.system.users.residents() if user.role == Role.ADMINISTRATOR else [user]
        reports = [self.analyticsUseCase.buildReport(meter.id, start, end) for person in people
                   for meter in self.system.meters.findByResident(person.id)
                   if resource in ('all', meter.energyType.value)]
        return start, end, window, resource, reports

    def handleExportReport(self, path, reports, start, end):
        admin = self.system.session.require().role == Role.ADMINISTRATOR
        export_report(path, reports, self.system.meters, period=(start, end), anonymized=admin)

    def close(self):
        self.system.notifier.removeObserver(self.presenter)
        self.system.session.logout()
        self.system.db.close()


def analysis_period(query, now):
    window = query.get('window', 'month')
    if query.get('from') or query.get('to'):
        start = datetime.strptime(query.get('from', ''), '%Y-%m-%d')
        end = datetime.strptime(query.get('to', ''), '%Y-%m-%d')
        if start >= end:
            raise DomainError('Начало периода должно быть раньше конца.')
        return start, end, 'custom'
    if window == 'week':
        day = datetime.strptime(query.get('date', now.strftime('%Y-%m-%d')), '%Y-%m-%d')
        start = day - timedelta(days=day.weekday())
        return start, start + timedelta(days=7), window
    if window == 'year':
        year = int(query.get('year', now.year))
        return datetime(year, 1, 1), datetime(year+1, 1, 1), window
    if window != 'month':
        raise DomainError('Выберите неделю, месяц или год.')
    month = datetime.strptime(query.get('period', now.strftime('%Y-%m'))+'-01', '%Y-%m-%d')
    return *month_range(month), window
