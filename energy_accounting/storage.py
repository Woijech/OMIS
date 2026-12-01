from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import bcrypt

from .domain import (Administrator, Appliance, ConsumptionLimit, DomainError, EnergyType,
                     Meter, MeterReading, Resident, Role, Tariff, TariffChangeRequest)
from .ports import IApplianceRepository, IPasswordHasher, IReadingRepository, ITariffRepository, IUserRepository


class Database:
    def __init__(self, path):
        if str(path) != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('PRAGMA foreign_keys = ON')
        self.connection.executescript('''
        CREATE TABLE IF NOT EXISTS users (
          id INTEGER PRIMARY KEY, full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
          password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('RESIDENT','ADMINISTRATOR')),
          apartment TEXT NOT NULL DEFAULT '', department TEXT NOT NULL DEFAULT '', current_tariff INTEGER);
        CREATE TABLE IF NOT EXISTS tariffs (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, energy_type TEXT NOT NULL,
          day_rate TEXT NOT NULL, night_rate TEXT NOT NULL, active INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS meters (
          id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL REFERENCES users(id),
          energy_type TEXT NOT NULL, serial TEXT NOT NULL UNIQUE);
        CREATE TABLE IF NOT EXISTS readings (
          id INTEGER PRIMARY KEY, meter_id INTEGER NOT NULL REFERENCES meters(id),
          day_value TEXT NOT NULL, night_value TEXT NOT NULL, reading_date TEXT NOT NULL,
          day_rate TEXT NOT NULL, night_rate TEXT NOT NULL,
          UNIQUE(meter_id, reading_date));
        CREATE INDEX IF NOT EXISTS readings_meter_date ON readings(meter_id, reading_date);
        CREATE TABLE IF NOT EXISTS appliances (
          id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL REFERENCES users(id),
          name TEXT NOT NULL, power TEXT NOT NULL, energy_type TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS appliance_catalog (
          id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, power TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS payments (
          id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL REFERENCES users(id),
          amount TEXT NOT NULL, paid_on TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS limits (
          id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL REFERENCES users(id),
          energy_type TEXT NOT NULL, value TEXT NOT NULL, UNIQUE(resident_id, energy_type));
        CREATE TABLE IF NOT EXISTS selections (
          resident_id INTEGER NOT NULL REFERENCES users(id), energy_type TEXT NOT NULL,
          tariff_id INTEGER NOT NULL REFERENCES tariffs(id), PRIMARY KEY(resident_id, energy_type));
        CREATE TABLE IF NOT EXISTS requests (
          id INTEGER PRIMARY KEY, resident_id INTEGER NOT NULL REFERENCES users(id),
          tariff_id INTEGER NOT NULL REFERENCES tariffs(id), status TEXT NOT NULL DEFAULT 'PENDING',
          created_at TEXT NOT NULL);
        CREATE UNIQUE INDEX IF NOT EXISTS one_pending_tariff_request
          ON requests(resident_id, tariff_id) WHERE status='PENDING';
        ''')

    def close(self):
        self.connection.close()


class BcryptPasswordHasher(IPasswordHasher):
    def hash(self, password):
        return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt(rounds=12)).decode('ascii')

    def matches(self, password, hash):
        try:
            return bcrypt.checkpw(password.encode('utf-8'), hash.encode('ascii'))
        except (ValueError, UnicodeError):
            return False


class UserRepository(IUserRepository):
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _user(row):
        if row is None:
            return None
        base = (row['id'], row['full_name'], row['email'], row['password_hash'], Role(row['role']))
        return (Resident(*base, row['apartment'], row['current_tariff']) if row['role'] == Role.RESIDENT
                else Administrator(*base, row['department']))

    def findByEmail(self, email):
        return self._user(self.db.connection.execute('SELECT * FROM users WHERE email=?', (email.strip(),)).fetchone())

    def findById(self, id):
        return self._user(self.db.connection.execute('SELECT * FROM users WHERE id=?', (id,)).fetchone())

    def residents(self):
        return [self._user(r) for r in self.db.connection.execute("SELECT * FROM users WHERE role='RESIDENT' ORDER BY id")]

    def save(self, user):
        c = self.db.connection
        try:
            with c:
                values = (user.fullName, user.email.lower().strip(), user.passwordHash, user.role.value,
                          getattr(user, 'apartmentNumber', ''), getattr(user, 'department', ''),
                          getattr(user, 'currentTariffId', None))
                if user.id:
                    c.execute('UPDATE users SET full_name=?,email=?,password_hash=?,role=?,apartment=?,department=?,current_tariff=? WHERE id=?', (*values, user.id))
                else:
                    user.id = c.execute('INSERT INTO users(full_name,email,password_hash,role,apartment,department,current_tariff) VALUES(?,?,?,?,?,?,?)', values).lastrowid
            return True
        except sqlite3.IntegrityError:
            raise DomainError('Этот email уже зарегистрирован.', ('email',)) from None


class TariffRepository(ITariffRepository):
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _tariff(r):
        return Tariff(r['id'], r['name'], EnergyType(r['energy_type']), Decimal(r['day_rate']),
                      Decimal(r['night_rate']), bool(r['active'])) if r else None

    def findAllActive(self):
        return [self._tariff(r) for r in self.db.connection.execute('SELECT * FROM tariffs WHERE active=1 ORDER BY id')]

    def findAll(self):
        return [self._tariff(r) for r in self.db.connection.execute('SELECT * FROM tariffs ORDER BY id')]

    def findById(self, id):
        return self._tariff(self.db.connection.execute('SELECT * FROM tariffs WHERE id=?', (id,)).fetchone())

    def save(self, t):
        c = self.db.connection
        values = (t.name, t.energyType.value, str(t.dayRate), str(t.nightRate), int(t.isActive))
        with c:
            if t.id:
                c.execute('UPDATE tariffs SET name=?,energy_type=?,day_rate=?,night_rate=?,active=? WHERE id=?', (*values, t.id))
            else:
                t.id = c.execute('INSERT INTO tariffs(name,energy_type,day_rate,night_rate,active) VALUES(?,?,?,?,?)', values).lastrowid
        return True

    def selected(self, residentId, energyType):
        row = self.db.connection.execute('SELECT t.* FROM selections s JOIN tariffs t ON t.id=s.tariff_id WHERE s.resident_id=? AND s.energy_type=?', (residentId, energyType.value)).fetchone()
        return self._tariff(row)


class MeterRepository:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _meter(r):
        return Meter(r['id'], r['resident_id'], EnergyType(r['energy_type']), r['serial']) if r else None

    def findById(self, id):
        return self._meter(self.db.connection.execute('SELECT * FROM meters WHERE id=?', (id,)).fetchone())

    def findByResident(self, residentId):
        return [self._meter(r) for r in self.db.connection.execute('SELECT * FROM meters WHERE resident_id=? ORDER BY id', (residentId,))]

    def save(self, meter):
        try:
            with self.db.connection:
                meter.id = self.db.connection.execute('INSERT INTO meters(resident_id,energy_type,serial) VALUES(?,?,?)', (meter.residentId, meter.energyType.value, meter.serialNumber)).lastrowid
        except sqlite3.IntegrityError:
            raise DomainError('Счётчик с таким номером уже существует.', ('serialNumber',)) from None
        return True


class ReadingRepository(IReadingRepository):
    def __init__(self, db, meterRepo, tariffRepo):
        self.db, self.meterRepo, self.tariffRepo = db, meterRepo, tariffRepo

    @staticmethod
    def _reading(r):
        return MeterReading(r['id'], r['meter_id'], Decimal(r['day_value']), Decimal(r['night_value']), datetime.fromisoformat(r['reading_date'])) if r else None

    def findLastByMeter(self, meterId):
        return self._reading(self.db.connection.execute('SELECT * FROM readings WHERE meter_id=? ORDER BY reading_date DESC LIMIT 1', (meterId,)).fetchone())

    def findByPeriod(self, meterId, start, end):
        return [self._reading(r) for r in self.db.connection.execute('SELECT * FROM readings WHERE meter_id=? AND reading_date>=? AND reading_date<? ORDER BY reading_date', (meterId, start.isoformat(), end.isoformat()))]

    def all(self, meterId):
        return self.findByPeriod(meterId, datetime.min, datetime.max)

    def saveReading(self, r):
        meter = self.meterRepo.findById(r.meterId)
        tariff = self.tariffRepo.selected(meter.residentId, meter.energyType) if meter else None
        if not tariff:
            raise DomainError('Для ресурса не выбран тариф. Отправьте заявку администратору.')
        try:
            with self.db.connection:
                r.id = self.db.connection.execute('INSERT INTO readings(meter_id,day_value,night_value,reading_date,day_rate,night_rate) VALUES(?,?,?,?,?,?)', (r.meterId, str(r.dayValue), str(r.nightValue), r.readingDate.isoformat(), str(tariff.dayRate), str(tariff.nightRate))).lastrowid
        except sqlite3.IntegrityError:
            raise DomainError('Показания на эту дату уже сохранены.', ('readingDate',)) from None
        return True

    def intervals(self, meterId, start, end):
        result, previous = [], None
        for row in self.db.connection.execute('SELECT * FROM readings WHERE meter_id=? AND reading_date<? ORDER BY reading_date', (meterId, end.isoformat())):
            current = self._reading(row)
            if previous and current.readingDate >= start:
                day = current.dayValue - previous.dayValue
                night = current.nightValue - previous.nightValue
                result.append({'date': current.readingDate, 'day': day, 'night': night,
                               'cost': day * Decimal(row['day_rate']) + night * Decimal(row['night_rate']),
                               'seconds': Decimal(str((current.readingDate - previous.readingDate).total_seconds()))})
            previous = current
        return result


class ApplianceRepository(IApplianceRepository):
    def __init__(self, db):
        self.db = db

    def findByResident(self, residentId):
        return [Appliance(r['id'], r['resident_id'], r['name'], Decimal(r['power']), EnergyType(r['energy_type']))
                for r in self.db.connection.execute('SELECT * FROM appliances WHERE resident_id=? ORDER BY id', (residentId,))]

    def save(self, a):
        with self.db.connection:
            a.id = self.db.connection.execute('INSERT INTO appliances(resident_id,name,power,energy_type) VALUES(?,?,?,?)', (a.residentId, a.name, str(a.powerWatts), a.energyType.value)).lastrowid
        return True

    def delete(self, id, residentId):
        with self.db.connection:
            return self.db.connection.execute('DELETE FROM appliances WHERE id=? AND resident_id=?', (id, residentId)).rowcount == 1

    def catalog(self):
        return list(self.db.connection.execute('SELECT * FROM appliance_catalog ORDER BY name'))

    def saveCatalogItem(self, id, name, power):
        c = self.db.connection
        try:
            with c:
                if id:
                    return c.execute('UPDATE appliance_catalog SET name=?, power=? WHERE id=?',
                                     (name, str(power), id)).rowcount == 1
                c.execute('INSERT INTO appliance_catalog(name, power) VALUES (?,?)', (name, str(power)))
                return True
        except sqlite3.IntegrityError:
            raise DomainError('Прибор с таким названием уже есть в справочнике.', ('name',)) from None

    def deleteCatalogItem(self, id):
        with self.db.connection:
            return self.db.connection.execute('DELETE FROM appliance_catalog WHERE id=?', (id,)).rowcount == 1


class PaymentRepository:
    def __init__(self, db):
        self.db = db

    def history(self, residentId):
        return list(self.db.connection.execute(
            'SELECT * FROM payments WHERE resident_id=? ORDER BY paid_on DESC, id DESC', (residentId,)))

    def save(self, residentId, amount, paidOn):
        with self.db.connection:
            self.db.connection.execute('INSERT INTO payments(resident_id, amount, paid_on) VALUES (?,?,?)',
                                       (residentId, str(amount), paidOn.isoformat()))


class LimitRepository:
    def __init__(self, db):
        self.db = db

    def find(self, residentId, energyType):
        r = self.db.connection.execute('SELECT * FROM limits WHERE resident_id=? AND energy_type=?', (residentId, energyType.value)).fetchone()
        return ConsumptionLimit(r['id'], r['resident_id'], Decimal(r['value']), EnergyType(r['energy_type'])) if r else None

    def save(self, limit):
        with self.db.connection:
            self.db.connection.execute('INSERT INTO limits(resident_id,energy_type,value) VALUES(?,?,?) ON CONFLICT(resident_id,energy_type) DO UPDATE SET value=excluded.value', (limit.residentId, limit.energyType.value, str(limit.monthlyLimitValue)))
        return True


class RequestRepository:
    def __init__(self, db):
        self.db = db

    def pending(self):
        return [TariffChangeRequest(r['id'], r['resident_id'], r['tariff_id'], r['status'], datetime.fromisoformat(r['created_at'])) for r in self.db.connection.execute("SELECT * FROM requests WHERE status='PENDING' ORDER BY id")]

    def history(self, residentId):
        return list(self.db.connection.execute('SELECT q.*,t.name FROM requests q JOIN tariffs t ON t.id=q.tariff_id WHERE resident_id=? ORDER BY q.id DESC', (residentId,)))

    def save(self, request):
        try:
            with self.db.connection:
                request.id = self.db.connection.execute('INSERT INTO requests(resident_id,tariff_id,status,created_at) VALUES(?,?,?,?)', (request.residentId, request.tariffId, request.status, request.createdAt.isoformat())).lastrowid
        except sqlite3.IntegrityError:
            raise DomainError('Такая заявка уже ожидает рассмотрения.') from None
        return True
