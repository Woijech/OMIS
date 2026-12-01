from datetime import datetime

from .domain import Administrator, Role
from .storage import (ApplianceRepository, BcryptPasswordHasher, Database, LimitRepository,
                      MeterRepository, PaymentRepository, ReadingRepository, RequestRepository, TariffRepository, UserRepository)
from .use_cases import (AnalyticsUseCase, AnomalousSpikeValidation, ApplianceUseCase, AuthUseCase,
                        EnergyAccountingUseCase, NegativeValueValidation, NotificationService, Session)
from .use_cases import TariffManagementUseCase


class Application:
    def __init__(self, path='data/energy.sqlite3', clock=datetime.now):
        self.db = Database(path)
        self.session = Session()
        self.users = UserRepository(self.db)
        self.tariffs = TariffRepository(self.db)
        self.meters = MeterRepository(self.db)
        self.readings = ReadingRepository(self.db, self.meters, self.tariffs)
        self.appliances = ApplianceRepository(self.db)
        self.limits = LimitRepository(self.db)
        self.payments = PaymentRepository(self.db)
        self.requests = RequestRepository(self.db)
        self.hasher = BcryptPasswordHasher()
        self.notifier = NotificationService()
        self.auth = AuthUseCase(self.users, self.hasher, self.session)
        self.energy = EnergyAccountingUseCase(self.readings, self.tariffs,
            [NegativeValueValidation(), AnomalousSpikeValidation()], self.notifier,
            self.meters, self.limits, self.session, clock, self.payments)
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
