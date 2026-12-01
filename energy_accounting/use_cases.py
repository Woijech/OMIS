from __future__ import annotations

import re
import secrets
from datetime import date, datetime, timedelta
from decimal import Decimal

from .domain import (ConsumptionLimit, DomainError, EnergyType, Meter, Report,
                     Resident, Role, TariffChangeRequest, number)
from .ports import IValidationStrategy


def month_range(at):
    start = at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, end


def previous_period_start(start, end):
    if start.year < 9999 or start.month < 12:
        month_start, month_end = month_range(start)
    else:
        month_start, month_end = None, None
    if start == month_start and end == month_end:
        return (start - timedelta(days=1)).replace(day=1) if start.year > 1 or start.month > 1 else datetime.min
    if start.month == start.day == end.month == end.day == 1 and end.year == start.year + 1:
        return start.replace(year=start.year - 1) if start.year > 1 else datetime.min
    return start - min(end - start, start - datetime.min)


class Session:
    def __init__(self):
        self.user = None
        self.token = None

    def require(self, role=None, residentId=None):
        if not self.user:
            raise DomainError('Войдите в систему.')
        if role is not None and self.user.role != role:
            raise DomainError('Это действие недоступно для вашей роли.')
        if residentId is not None and self.user.role != Role.ADMINISTRATOR and self.user.id != residentId:
            raise DomainError('Нет доступа к данным другой квартиры.')
        return self.user

    def logout(self):
        self.user = self.token = None


class NegativeValueValidation(IValidationStrategy):
    def validate(self, reading, previous):
        if not all(v.is_finite() and v >= 0 for v in (reading.dayValue, reading.nightValue)):
            return False
        return previous is None or (reading.dayValue >= previous.dayValue and reading.nightValue >= previous.nightValue)


class AnomalousSpikeValidation(IValidationStrategy):
    def __init__(self, maxMultiplier=Decimal(10)):
        self.maxMultiplier = maxMultiplier
        self.previousDaily = None
        self.initialDailyLimit = Decimal(1000)

    def validate(self, reading, previous):
        if previous is None:
            return True
        days = Decimal(str((reading.readingDate - previous.readingDate).total_seconds())) / 86400
        if days <= 0:
            return False
        daily = (reading.dayValue - previous.dayValue + reading.nightValue - previous.nightValue) / days
        threshold = self.initialDailyLimit if not self.previousDaily else self.previousDaily * self.maxMultiplier
        return daily <= threshold


class NotificationService:
    def __init__(self):
        self.observers = []

    def registerObserver(self, o):
        if o not in self.observers:
            self.observers.append(o)

    def removeObserver(self, o):
        if o in self.observers:
            self.observers.remove(o)

    def notifyObservers(self, message, userId):
        for observer in tuple(self.observers):
            observer.update(message, userId)


class AuthUseCase:
    def __init__(self, userRepo, hasher, session):
        self.userRepo, self.hasher, self.session = userRepo, hasher, session

    def register(self, user, password):
        if not isinstance(user, Resident) or user.id:
            raise DomainError('Самостоятельно можно зарегистрировать только нового жильца.')
        self.validateCredentials(user, password)
        if not user.apartmentNumber.strip() or len(user.apartmentNumber.strip()) > 30:
            raise DomainError('Введите номер квартиры длиной до 30 символов.', ('apartmentNumber',))
        user.fullName = user.fullName.strip()
        user.email = user.email.strip().lower()
        user.apartmentNumber = user.apartmentNumber.strip()
        user.passwordHash = self.hasher.hash(password)
        return self.userRepo.save(user)

    @staticmethod
    def validateCredentials(user, password):
        if not user.fullName.strip() or len(user.fullName) > 150:
            raise DomainError('Введите ФИО длиной до 150 символов.', ('fullName',))
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', user.email.strip()) or len(user.email) > 254:
            raise DomainError('Введите корректный email.', ('email',))
        if len(password) < 8 or len(password.encode('utf-8')) > 72:
            raise DomainError('Пароль: минимум 8 символов, максимум 72 байта UTF-8.', ('password',))

    def login(self, email, password):
        self.session.logout()
        user = self.userRepo.findByEmail(email)
        if user is None or not self.hasher.matches(password, user.passwordHash):
            raise DomainError('Неверный email или пароль.', ('email', 'password'))
        self.session.user = user
        self.session.token = secrets.token_urlsafe(32)
        return self.session.token


class EnergyAccountingUseCase:
    def __init__(self, readingRepo, tariffRepo, strategies, notifier, meterRepo, limitRepo, session, clock=datetime.now, paymentRepo=None):
        self.readingRepo, self.tariffRepo = readingRepo, tariffRepo
        self.strategies, self.notifier = strategies, notifier
        self.meterRepo, self.limitRepo, self.session, self.clock = meterRepo, limitRepo, session, clock
        self.paymentRepo = paymentRepo

    def addReading(self, meterId, reading):
        meter = self.meterRepo.findById(meterId)
        if not meter:
            raise DomainError('Счётчик не найден.')
        self.session.require(Role.RESIDENT, meter.residentId)
        if reading.meterId != meterId:
            raise DomainError('Показания относятся к другому счётчику.')
        reading.dayValue = number(reading.dayValue, 'dayValue')
        reading.nightValue = number(reading.nightValue, 'nightValue')
        if not isinstance(reading.readingDate, datetime) or reading.readingDate.tzinfo is not None:
            raise DomainError('Укажите локальные дату и время.', ('readingDate',))
        if reading.readingDate > self.clock():
            raise DomainError('Нельзя вносить показания из будущего.', ('readingDate',))
        if meter.energyType != EnergyType.ELECTRICITY and reading.nightValue:
            raise DomainError('Для воды и газа используйте только поле «День / значение».', ('nightValue',))
        previous = self.readingRepo.findLastByMeter(meterId)
        if previous and reading.readingDate <= previous.readingDate:
            raise DomainError('Новая дата должна быть позже предыдущих показаний.', ('readingDate',))
        history = self.readingRepo.all(meterId)
        for strategy in self.strategies:
            if isinstance(strategy, AnomalousSpikeValidation):
                strategy.initialDailyLimit = Decimal(1000 if meter.energyType == EnergyType.ELECTRICITY else 100)
                strategy.previousDaily = None
                for a, b in reversed(list(zip(history, history[1:]))):
                    consumption = b.dayValue-a.dayValue+b.nightValue-a.nightValue
                    if consumption > 0:
                        days = Decimal(str((b.readingDate-a.readingDate).total_seconds())) / 86400
                        strategy.previousDaily = consumption / days
                        break
            if not strategy.validate(reading, previous):
                message = ('Показания не могут быть меньше предыдущих.' if isinstance(strategy, NegativeValueValidation)
                           else 'Обнаружен аномальный скачок расхода. Проверьте значения и дату.')
                raise DomainError(message, ('dayValue', 'nightValue'))
        self.readingRepo.saveReading(reading)
        self.checkLimitAndNotify(meter.residentId)
        return True

    def calculateMonthlyCost(self, residentId):
        self.session.require(residentId=residentId)
        start, end = month_range(self.clock())
        cost = sum((row['cost'] for m in self.meterRepo.findByResident(residentId)
                    for row in self.readingRepo.intervals(m.id, start, end)), Decimal(0))
        return cost.quantize(Decimal('.01'))

    def consumption(self, residentId, energyType, start=None, end=None):
        self.session.require(residentId=residentId)
        if start is None:
            start, end = month_range(self.clock())
        return sum((r['day'] + r['night'] for m in self.meterRepo.findByResident(residentId)
                    if m.energyType == energyType for r in self.readingRepo.intervals(m.id, start, end)), Decimal(0))

    def checkLimitAndNotify(self, residentId):
        self.session.require(residentId=residentId)
        exceeded = False
        for energyType in EnergyType:
            limit = self.limitRepo.find(residentId, energyType)
            if limit and limit.isExceeded(self.consumption(residentId, energyType)):
                self.notifier.notifyObservers(f'{energyType.label}: превышен месячный лимит {limit.monthlyLimitValue} {energyType.unit}.', residentId)
                exceeded = True
        return exceeded

    def averageConsumption(self, meterId, period):
        meter = self.meterRepo.findById(meterId)
        if not meter:
            raise DomainError('Счётчик не найден.')
        self.session.require(residentId=meter.residentId)
        end = self.clock() + timedelta(microseconds=1)
        days = {'week': 7, 'month': 30, 'year': 365, 'неделя': 7, 'месяц': 30, 'год': 365}.get(period)
        if days is None:
            raise DomainError('Период: week, month или year.')
        rows = self.readingRepo.intervals(meterId, end-timedelta(days=days), end)
        return sum((r['day']+r['night'] for r in rows), Decimal(0)) / days

    def addMeter(self, serialNumber, energyType):
        user = self.session.require(Role.RESIDENT)
        if not serialNumber.strip() or len(serialNumber) > 100:
            raise DomainError('Введите номер счётчика длиной до 100 символов.', ('serialNumber',))
        meter = Meter(0, user.id, energyType, serialNumber.strip())
        self.meterRepo.save(meter)
        return meter

    def setLimit(self, energyType, value):
        user = self.session.require(Role.RESIDENT)
        self.limitRepo.save(ConsumptionLimit(0, user.id, number(value, 'monthlyLimitValue', True), energyType))
        self.checkLimitAndNotify(user.id)

    def recordPayment(self, amount, paidOn):
        user = self.session.require(Role.RESIDENT)
        amount = number(amount, 'amount', True)
        if amount != amount.quantize(Decimal('.01')):
            raise DomainError('Укажите сумму с точностью до копейки.', ('amount',))
        if not isinstance(paidOn, date) or isinstance(paidOn, datetime) or paidOn > self.clock().date():
            raise DomainError('Укажите дату платежа, которая уже наступила.', ('paidOn',))
        self.paymentRepo.save(user.id, amount, paidOn)


class ApplianceUseCase:
    def __init__(self, applianceRepo, session):
        self.applianceRepo, self.session = applianceRepo, session

    def addAppliance(self, a):
        self.session.require(Role.RESIDENT, a.residentId)
        a.name, a.powerWatts = self.applianceDetails(a.name, a.powerWatts)
        if a.energyType != EnergyType.ELECTRICITY:
            raise DomainError('Мощность в ваттах применима только к электроприборам.')
        return self.applianceRepo.save(a)

    def estimateConsumption(self, residentId):
        self.session.require(residentId=residentId)
        # Модель не задаёт время работы: возвращается оценка за один час при полной мощности.
        return sum((a.powerWatts for a in self.applianceRepo.findByResident(residentId)), Decimal(0)) / 1000

    def removeAppliance(self, id):
        user = self.session.require(Role.RESIDENT)
        if not self.applianceRepo.delete(id, user.id):
            raise DomainError('Прибор не найден в вашей квартире.')

    @staticmethod
    def applianceDetails(name, power):
        name = name.strip()
        if not name or len(name) > 150:
            raise DomainError('Введите название прибора длиной до 150 символов.', ('name',))
        return name, number(power, 'powerWatts', True)

    def saveCatalogItem(self, id, name, power):
        self.session.require(Role.ADMINISTRATOR)
        name, power = self.applianceDetails(name, power)
        if not self.applianceRepo.saveCatalogItem(id, name, power):
            raise DomainError('Прибор не найден в справочнике.')

    def removeCatalogItem(self, id):
        self.session.require(Role.ADMINISTRATOR)
        if not self.applianceRepo.deleteCatalogItem(id):
            raise DomainError('Прибор не найден в справочнике.')


class AnalyticsUseCase:
    def __init__(self, readingRepo, meterRepo, session):
        self.readingRepo, self.meterRepo, self.session = readingRepo, meterRepo, session

    def buildReport(self, meterId, start, end):
        meter = self.meterRepo.findById(meterId)
        if not meter:
            raise DomainError('Счётчик не найден.')
        self.session.require(residentId=meter.residentId)
        if start.tzinfo or end.tzinfo or start >= end:
            raise DomainError('Начало периода должно быть раньше конца.', ('start', 'end'))
        rows = self.readingRepo.intervals(meterId, start, end)
        previous = self.readingRepo.intervals(meterId, previous_period_start(start, end), start)
        day = sum((r['day'] for r in rows), Decimal(0))
        night = sum((r['night'] for r in rows), Decimal(0))
        prev_total = sum((r['day']+r['night'] for r in previous), Decimal(0))
        days = Decimal(str((end-start).total_seconds())) / 86400
        comparison = ((day+night-prev_total) / prev_total * 100) if prev_total else None
        return Report([], (day+night)/days, comparison, meterId, start, end, day, night,
                      sum((r['cost'] for r in rows), Decimal(0)).quantize(Decimal('.01')), rows,
                      previousTotal=prev_total)


class TariffManagementUseCase:
    def __init__(self, tariffRepo, notifier, session, requestRepo, userRepo):
        self.tariffRepo, self.notifier, self.session = tariffRepo, notifier, session
        self.requestRepo, self.userRepo = requestRepo, userRepo

    @staticmethod
    def validate(t):
        if not t.name.strip() or len(t.name) > 150:
            raise DomainError('Введите название тарифа длиной до 150 символов.', ('name',))
        t.name = t.name.strip()
        t.dayRate, t.nightRate = number(t.dayRate, 'dayRate'), number(t.nightRate, 'nightRate')
        if t.energyType != EnergyType.ELECTRICITY and t.dayRate != t.nightRate:
            raise DomainError('Для воды и газа дневная и ночная ставки должны совпадать.', ('nightRate',))

    def createTariff(self, t):
        self.session.require(Role.ADMINISTRATOR)
        if t.id:
            raise DomainError('У нового тарифа не должно быть идентификатора.')
        self.validate(t)
        return self.tariffRepo.save(t)

    def updateTariff(self, t):
        self.session.require(Role.ADMINISTRATOR)
        original = self.tariffRepo.findById(t.id)
        if original is None:
            raise DomainError('Тариф не найден.')
        if t.energyType != original.energyType:
            raise DomainError('Нельзя менять ресурс существующего тарифа.')
        self.validate(t)
        self.tariffRepo.save(t)
        self.notifier.notifyObservers('Тариф обновлён. Ставки применятся к последующим показаниям.', 0)
        return True

    def listActive(self):
        self.session.require()
        return self.tariffRepo.findAllActive()

    def requestChange(self, tariffId):
        user = self.session.require(Role.RESIDENT)
        tariff = self.tariffRepo.findById(tariffId)
        if not tariff or not tariff.isActive:
            raise DomainError('Тариф недоступен.')
        current = self.tariffRepo.selected(user.id, tariff.energyType)
        if current and current.id == tariffId:
            raise DomainError('Этот тариф уже выбран.')
        return self.requestRepo.save(TariffChangeRequest(0, user.id, tariffId))

    def decideRequest(self, requestId, approve):
        self.session.require(Role.ADMINISTRATOR)
        c = self.requestRepo.db.connection
        with c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute("SELECT * FROM requests WHERE id=? AND status='PENDING'", (requestId,)).fetchone()
            if row is None:
                raise DomainError('Заявка уже рассмотрена или не найдена.')
            tariff = self.tariffRepo.findById(row['tariff_id'])
            if approve and not tariff.isActive:
                raise DomainError('Тариф деактивирован. Отклоните заявку или активируйте тариф.')
            if approve:
                c.execute('INSERT INTO selections(resident_id,energy_type,tariff_id) VALUES(?,?,?) ON CONFLICT(resident_id,energy_type) DO UPDATE SET tariff_id=excluded.tariff_id', (row['resident_id'], tariff.energyType.value, tariff.id))
                if tariff.energyType == EnergyType.ELECTRICITY:
                    c.execute('UPDATE users SET current_tariff=? WHERE id=?', (tariff.id, row['resident_id']))
            c.execute('UPDATE requests SET status=? WHERE id=?', ('APPROVED' if approve else 'REJECTED', requestId))
        self.notifier.notifyObservers('Заявка на смену тарифа ' + ('одобрена.' if approve else 'отклонена.'), row['resident_id'])
        return True
