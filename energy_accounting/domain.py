from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import Enum


class DomainError(ValueError):
    def __init__(self, message: str, fields: tuple[str, ...] = ()):
        super().__init__(message)
        self.fields = fields


def number(value, field_name='value', positive=False) -> Decimal:
    try:
        result = Decimal(str(value).strip().replace(',', '.'))
    except (InvalidOperation, ValueError, TypeError):
        raise DomainError('Введите корректное число.', (field_name,)) from None
    if not result.is_finite() or result < 0 or (positive and result == 0):
        raise DomainError('Значение должно быть положительным.' if positive else
                          'Значение должно быть конечным и неотрицательным.', (field_name,))
    if result > Decimal('999999999999.999999') or result.as_tuple().exponent < -6:
        raise DomainError('Допускается до 12 знаков до запятой и 6 после.', (field_name,))
    return result


class Role(str, Enum):
    RESIDENT = 'RESIDENT'
    ADMINISTRATOR = 'ADMINISTRATOR'


class EnergyType(str, Enum):
    ELECTRICITY = 'ELECTRICITY'
    COLD_WATER = 'COLD_WATER'
    HOT_WATER = 'HOT_WATER'
    GAS = 'GAS'

    @property
    def label(self):
        return {'ELECTRICITY': 'Электричество', 'COLD_WATER': 'Холодная вода',
                'HOT_WATER': 'Горячая вода', 'GAS': 'Газ'}[self.value]

    @property
    def unit(self):
        return 'кВт·ч' if self == self.ELECTRICITY else 'м³'


@dataclass
class User(ABC):
    id: int
    fullName: str
    email: str
    passwordHash: str
    role: Role

    @abstractmethod
    def __post_init__(self):
        pass


@dataclass
class Resident(User):
    apartmentNumber: str = ''
    currentTariffId: int | None = None

    def __post_init__(self):
        self.role = Role.RESIDENT


@dataclass
class Administrator(User):
    department: str = 'Управление домом'

    def __post_init__(self):
        self.role = Role.ADMINISTRATOR


@dataclass
class Meter:
    id: int
    residentId: int
    energyType: EnergyType
    serialNumber: str


@dataclass
class MeterReading:
    id: int
    meterId: int
    dayValue: Decimal
    nightValue: Decimal
    readingDate: datetime


@dataclass
class Appliance:
    id: int
    residentId: int
    name: str
    powerWatts: Decimal
    energyType: EnergyType = EnergyType.ELECTRICITY


@dataclass
class Tariff:
    id: int
    name: str
    energyType: EnergyType
    dayRate: Decimal
    nightRate: Decimal
    isActive: bool = True


@dataclass
class ConsumptionLimit:
    id: int
    residentId: int
    monthlyLimitValue: Decimal
    energyType: EnergyType = EnergyType.ELECTRICITY

    def isExceeded(self, currentValue: Decimal) -> bool:
        return currentValue > self.monthlyLimitValue


@dataclass
class Report:
    peakHours: list[datetime]
    averageDaily: Decimal
    comparisonPrevPeriod: Decimal | None
    meterId: int = 0
    start: datetime | None = None
    end: datetime | None = None
    totalDay: Decimal = Decimal(0)
    totalNight: Decimal = Decimal(0)
    totalCost: Decimal = Decimal(0)
    rows: list[dict] = field(default_factory=list)
    note: str = 'Пиковые часы нельзя определить по накопительным показаниям без почасовой телеметрии.'
    previousTotal: Decimal = Decimal(0)


@dataclass
class TariffChangeRequest:
    id: int
    residentId: int
    tariffId: int
    status: str = 'PENDING'
    createdAt: datetime = field(default_factory=datetime.now)
