from abc import ABC, abstractmethod


class IValidationStrategy(ABC):
    @abstractmethod
    def validate(self, reading, previous): pass


class IObserver(ABC):
    @abstractmethod
    def update(self, message, userId): pass


class IUserRepository(ABC):
    @abstractmethod
    def findByEmail(self, email): pass

    @abstractmethod
    def save(self, user): pass


class IReadingRepository(ABC):
    @abstractmethod
    def findLastByMeter(self, meterId): pass

    @abstractmethod
    def saveReading(self, r): pass

    @abstractmethod
    def findByPeriod(self, meterId, start, end): pass


class ITariffRepository(ABC):
    @abstractmethod
    def findAllActive(self): pass

    @abstractmethod
    def findById(self, id): pass

    @abstractmethod
    def save(self, t): pass


class IApplianceRepository(ABC):
    @abstractmethod
    def findByResident(self, residentId): pass

    @abstractmethod
    def save(self, a): pass


class IPasswordHasher(ABC):
    @abstractmethod
    def hash(self, password): pass

    @abstractmethod
    def matches(self, password, hash): pass
