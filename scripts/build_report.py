from __future__ import annotations

import json
import re
from pathlib import Path
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'outputs'
OUT.mkdir(exist_ok=True)
doc = Document()
section = doc.sections[0]
section.page_width, section.page_height = Inches(8.5), Inches(11)
section.top_margin = section.bottom_margin = Inches(.65)
section.left_margin = section.right_margin = Inches(.75)
normal = doc.styles['Normal']
normal.font.name = 'Times New Roman'
normal.font.size = Pt(11)
normal.paragraph_format.space_after = Pt(6)
normal.paragraph_format.line_spacing = 1.12
for name, size in [('Title',22),('Heading 1',16),('Heading 2',13)]:
    style = doc.styles[name]
    style.font.name = 'Times New Roman'
    style.font.size = Pt(size)
    style.font.color.rgb = RGBColor(0,0,0)
    style.font.bold = True
    style.paragraph_format.space_before = Pt(10)
    style.paragraph_format.space_after = Pt(8)
footer = section.footer.paragraphs[0]
footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = footer.add_run()
f = OxmlElement('w:fldSimple'); f.set(qn('w:instr'), 'PAGE');r._r.addnext(f)


def para(text='', style=None):
    return doc.add_paragraph(text, style)


def heading(text, level=1):
    return doc.add_heading(text,level)


def page(title):
    doc.add_page_break()
    heading(title)


def table(headers, rows, widths=None):
    t = doc.add_table(rows=1, cols=len(headers))
    t.autofit = False
    if widths:
        for c,w in zip(t.columns,widths): c.width = Inches(w)
    for i, h in enumerate(headers): t.rows[0].cells[i].text = h
    for row in rows:
        for c,v in zip(t.add_row().cells,row): c.text = str(v).replace('`','')
    for ri,row in enumerate(t.rows):
        for ci,c in enumerate(row.cells):
            if widths: c.width= Inches(widths[ci])
            c.vertical_alignment = 1
            tcPr=c._tc.get_or_add_tcPr()
            borders=OxmlElement('w:tcBorders')
            for name in ['top','left','bottom','right']:
                b=OxmlElement('w:'+name);b.set(qn('w:val'),'single');b.set(qn('w:sz'),'4');b.set(qn('w:color'),'D9D9D9');borders.append(b)
            tcPr.append(borders)
            mar=OxmlElement('w:tcMar')
            for side in ['top','left','bottom','right']:
                v=OxmlElement('w:'+side);v.set(qn('w:w'),'65');v.set(qn('w:type'),'dxa');mar.append(v)
            tcPr.append(mar)
            shade=OxmlElement('w:shd');shade.set(qn('w:fill'),'E2E8F0' if ri==0 else ('F8FAFC' if ri%2==0 else 'FFFFFF'));tcPr.append(shade)
            for p in c.paragraphs:
                p.paragraph_format.space_after=Pt(2)
                p.paragraph_format.line_spacing=1.05
                for r in p.runs:
                    r.font.size=Pt(9)
                    r.font.bold=ri==0
        if ri==0:
            repeat=OxmlElement('w:tblHeader');row._tr.get_or_add_trPr().append(repeat)
        else:
            cant=OxmlElement('w:cantSplit');row._tr.get_or_add_trPr().append(cant)
    para()
    return t

p=para('Белорусский государственный университет\nинформатики и радиоэлектроники')
p.alignment=WD_ALIGN_PARAGRAPH.CENTER
para('Факультет информационных технологий и управления\nКафедра интеллектуальных информационных технологий').alignment=WD_ALIGN_PARAGRAPH.CENTER
para('\n\n')
para('Отчёт по лабораторной работе 2', 'Title').alignment=WD_ALIGN_PARAGRAPH.CENTER
para('Реализация объектной модели', 'Heading 1').alignment=WD_ALIGN_PARAGRAPH.CENTER
para('Объектное моделирование интеллектуальных систем').alignment=WD_ALIGN_PARAGRAPH.CENTER
para('Система автоматизированного учёта и анализа\nэнергопотребления в доме').alignment=WD_ALIGN_PARAGRAPH.CENTER
para('Вариант исходной модели 5').alignment=WD_ALIGN_PARAGRAPH.CENTER
para('\n\n')
para('Выполнил ____________________________________')
para('Группа ______________________________________')
para('Проверил ____________________________________')
para('\n')
para('Минск 2026').alignment=WD_ALIGN_PARAGRAPH.CENTER

page('1 Задание и результат')
para('Цель работы — реализовать выданную объектную модель системы учёта ресурсов дома, проверить её согласованность и воспроизвести описанный пользовательский интерфейс. Основание — раздел «Лабораторная работа 2. Реализация объектной модели» и приложение 3 лабораторного практикума.')
para('Разработано веб-приложение «ЭнергоУчёт» на Python с базой SQLite. Реализованы все 33 типа, 42 метода и 51 атрибут базовой диаграммы, все 11 исходных экранов и диалогов, работа основных сценариев и экспорт отчётов. Исходные имена классов и методов сохранены.')
table(['Требование','Результат'],[
 ['Составить список ошибок','25 ошибок и неточностей модели с привязкой к исходным материалам и критериям приложения 3'],
 ['Реализовать объектную модель','Domain, Application, Presentation, Infrastructure; интерфейсы, стратегии, Observer и bcrypt'],
 ['Приложение запускается и страницы связаны','FastAPI; вход, регистрация, 4 раздела жильца, 3 раздела администратора, модальные формы'],
 ['Реализовать поведение','Учёт ресурсов, тарифы, лимиты, приборы, аналитика, заявки и экспорт'],
 ['Исходники на GitHub и ссылка в отчёте','Локальные исходники подготовлены. Публикация ожидает адрес целевого репозитория; ссылка пока отсутствует']
 ],[2.0,5.0])
heading('Исходные материалы',2)
para('ОМИС_лабораторный_практикум.docx; архив ОМИС-20261122T035253Z-1-001.zip: документ омис1часть.docx и шесть отдельных PNG-диаграмм. Для классов использован полный исходник PlantUML из метаданных class.png, включая часть, обрезанную на изображении. Требования взяты из содержания модели; посторонний текст в метаданных не исполнялся.')
para('Направления облачной синхронизации, IoT и ML указаны в материалах как развитие. Они не смешаны с базовой реализацией. Дополнения для неполных частей модели приведены ниже и не заменяют согласование с преподавателем.')

page('2 Архитектура и соответствие модели')
para('Точка входа main.py запускает FastAPI-приложение и создаёт Application. Класс Application выполняет сборку зависимостей: SQLite-репозитории передаются сценариям через конструкторы. Веб-обработчики читают состояние и передают изменения сценариям; сценарии вызывают репозитории.')
para('Схема вызовов: веб-обработчик → UseCase → интерфейс репозитория → SQLite. В исходной объектной модели сохранены уведомления NotificationService → IObserver → DashboardPresenter. Объекты Resident и Administrator наследуют абстрактный User; стратегии валидации реализуют IValidationStrategy; хешировщик реализует IPasswordHasher.')
table(['Расположение','Типы базовой UML'],[
 ['domain.py','Role, EnergyType, User, Resident, Administrator, Meter, MeterReading, Appliance, Tariff, ConsumptionLimit, Report'],
 ['ports.py','IValidationStrategy, IObserver, IUserRepository, IReadingRepository, ITariffRepository, IApplianceRepository, IPasswordHasher'],
 ['use_cases.py','NegativeValueValidation, AnomalousSpikeValidation, NotificationService, AuthUseCase, EnergyAccountingUseCase, ApplianceUseCase, AnalyticsUseCase, TariffManagementUseCase'],
 ['storage.py','UserRepository, ReadingRepository, TariffRepository, ApplianceRepository, BcryptPasswordHasher'],
 ['ui.py','UIController, DashboardPresenter']
 ],[1.45,5.55])
para('Проверка scripts/check_model.py сопоставляет код с полным исходным PlantUML. BigDecimal отображён в Decimal, LocalDateTime — в datetime, List<T> — в list. Имена параметров from и pass заменены на start и password, поскольку исходные имена зарезервированы Python.')
heading('Дополнения для исполнимой модели',2)
para('Добавлены Application, Database, Session, MeterRepository, LimitRepository, RequestRepository и TariffChangeRequest. Сущности и методы базовой модели сохранены. Добавлены назначения тарифов по ресурсам, история ставок в показаниях и тип ресурса в лимите. Эти дополнения закрывают действия макетов и пробелы диаграммы; перечень приведён в docs/СООТВЕТСТВИЕ.md.')

page('3 Реализация поведения')
table(['Сценарий','Реализованные действия'],[
 ['Авторизация','Регистрация только жильца, проверка email и пароля, bcrypt с солью, вход, выход, защита операций по роли и владельцу'],
 ['Учёт показаний','Добавление счётчика; ввод T1/T2; сервер фиксирует дату; неотрицательные числа; запрет уменьшения и проверка аномального расхода'],
 ['Начисления и лимиты','Расход между последовательными показаниями, помесячная стоимость, отдельные лимиты ресурсов, уведомления Observer'],
 ['Электроприборы','Добавление и удаление; суммарная мощность; энергия за один час одновременной работы'],
 ['Аналитика','Выбор месяца и ресурса, интервалы расхода, сравнение по дням с предыдущим месяцем, PDF/XLSX/CSV'],
 ['Тарифы','Создание и изменение администратором, деактивация, заявки жильца, проверка дубликатов, одобрение и отклонение, история решений'],
 ['Статистика дома','Число жильцов и квартир, расход отдельно по ресурсам, перерасход, начисления и месячный график электричества']
 ],[1.5,5.5])
heading('Правила вычислений',2)
para('Стоимость интервала = ΔT1 × дневная ставка + ΔT2 × ночная ставка. Первый ввод задаёт начальные значения без начисления. Ставки фиксируются при сохранении конечного показания; изменение тарифа не пересчитывает сохранённые интервалы. Для смены ставки посередине интервала нужно промежуточное показание до смены тарифа.')
para('Расход интервала относится к дате его завершения. Период имеет вид [начало, конец). Среднее равно расходу завершённых интервалов, делённому на число дней выбранного периода. Если предыдущий расход равен нулю, процент изменения не определяется. Пиковые часы без телеметрии не вычисляются.')
para('Аномалия — суточный расход более чем в 10 раз выше предыдущего ненулевого интервала. До появления такой истории используется учебный предел 1000 кВт·ч/сутки или 100 м³/сутки; это не норматив. Лимит превышен только при строгом неравенстве расход > лимит.')

page('4 Ошибки исходной модели')
para('Список составлен до изменения реализации по тексту, диаграммам и полному PlantUML. Критерии приложения 3 указаны там, где они прямо применимы. Неполнота поведения выделена отдельно от ошибок нотации. Отсутствие класса в обрезанной части PNG не считалось доказательством отсутствия в модели.')
text=(ROOT/'docs/ОШИБКИ_МОДЕЛИ.md').read_text()
error_rows=[]
for line in text.splitlines():
    if re.match(r'\| \d+ \|',line):
        parts=[x.strip().replace('`','') for x in line.strip('|').split('|')]
        error_rows.append([parts[0], parts[1], parts[2]+'\nРешение: '+parts[3]])
table(['№','Источник и критерий','Ошибка и решение'],error_rows,[.3,1.7,5.0])
para('Методичка разрешает самостоятельно детализировать неописанные части, но требует согласования отклонений. Назначения тарифов и лимитов по ресурсам, заявки и точку сборки нужно показать преподавателю как уточнения неполной модели. Согласование не заявляется как уже полученное.')

page('5 Проверка реализации')
para('Проверки выполнены 22 ноября 2026 года в Linux, Python 3.13 и виртуальном дисплее Xvfb. Для модульных проверок и сценариев UI используются временные базы. Тесты не изменяют пользовательскую базу.')
table(['Проверка','Ожидаемый результат','Факт'],[
 ['scripts/check_model.py','Все исходные типы, методы, атрибуты присутствуют','33 типа, 42 метода, 51 атрибут'],
 ['tests/test_model.py','Верные расчёты, сохранение и обработка отказов','14 тестов пройдены'],
 ['tests/test_exports.py','XLSX и CSV не исполняют пользовательский текст как формулы; PDF создаётся','3 теста пройдены'],
 ['docs/ПРОВЕРКА_ИНТЕРФЕЙСА.md','11 макетов сопоставлены со страницами и действиями web-приложения','Маршруты указаны в таблице соответствия'],
 ['Повторный запуск','SQLite сохраняет приборы и учётные записи','Подтверждено тестом persistence'],
 ['Чужие данные','Жилец не может изменить или запросить чужие данные через сценарий','Проверено для показаний, аналитики и начислений'],
 ['Смена тарифа','Изменение ставки не меняет старые начисления','18 BYN старый интервал + 50 BYN новый = 68 BYN'],
 ['Граничные значения','NaN, Infinity, отрицательные числа, неверные и будущие даты отклоняются','Проверено; ошибочная запись не сохраняется']
 ],[1.65,3.7,1.65])
para('Пример проверки денег: T1 1000 → 1100, T2 200 → 250, ставки 0,18 и 0,12 BYN. Стоимость = 100 × 0,18 + 50 × 0,12 = 24,00 BYN. Среднее для ноября: 150 / 30 = 5 кВт·ч в день.')
para('Веб-интерфейс реализован в web/app.py, оформление — в web/static/app.css. Сопоставление 11 экранов со страницами и действиями приведено в docs/ПРОВЕРКА_ИНТЕРФЕЙСА.md. Текущий запуск проверяется командой python -m py_compile main.py web/app.py. Автоматические UI-тесты для браузерных страниц в комплекте не заявлены.')

page('6 Запуск и исходный код')
para('Требуется Python 3.11 или новее. Установите зависимости командой python -m pip install -r requirements.txt. Для учебного показа выполните python main.py --demo, затем откройте http://127.0.0.1:8000 в браузере. Также можно использовать run_demo.bat или run_demo.sh.')
table(['Роль','Email','Пароль'],[
 ['Жилец','resident@demo.local','ResidentDemo2026!'],
 ['Администратор','admin@demo.local','AdminDemo2026!']
 ],[1.3,2.8,2.9])
para('Демо хранится отдельно в data/demo.sqlite3; все данные и ставки обозначены как учебные. Чистая база: python main.py --create-admin, затем python main.py. Администратор создаёт тарифы; жилец регистрируется, добавляет счётчики и лимиты в личном кабинете и подаёт заявки на тарифы. После одобрения можно вводить показания.')
heading('Исходный код',2)
para('Локальные исходники находятся в комплекте лабораторной работы. Адрес GitHub пока не указан пользователем. Публикация не выполнена, ссылка отсутствует. Этот пункт методички остаётся открытым до предоставления целевого репозитория и загрузки кода.')
heading('Ограничения и согласование',2)
para('Реализована базовая модель; направления облака, IoT и ML не входят в эту версию. Реальные пиковые часы и фактическая энергия каждого прибора не определяются по имеющимся данным. Локальный файл SQLite доступен владельцу компьютера; приложение не является многопользовательским сетевым сервисом.')
para('Титульные данные исполнителя и проверяющего оставлены для заполнения: они не были сообщены для этой работы. Данные автора исходной лабораторной № 1 не перенесены автоматически.')
para('Перед сдачей необходимо указать исполнителя, группу и проверяющего; опубликовать исходники и вставить GitHub URL; показать преподавателю зафиксированные уточнения модели.')

shots=[
 ('01_login','Макет спецификации: вход в систему'),('02_registration','Макет спецификации: регистрация жильца'),
 ('03_dashboard','Макет спецификации: дашборд жильца'),('04_reading_dialog','Макет спецификации: ввод показаний'),
 ('05_appliances','Макет спецификации: электроприборы'),('06_analytics','Макет спецификации: аналитика и отчёты'),
 ('07_tariffs','Макет спецификации: каталог тарифов'),('08_tariff_confirmation','Макет спецификации: подтверждение заявки'),
 ('09_admin_requests','Макет спецификации: заявки администратора'),('10_admin_tariffs','Макет спецификации: справочник тарифов'),
 ('11_admin_statistics','Макет спецификации: статистика дома')]
for i,(name,caption) in enumerate(shots):
    if i%2==0: page('Приложение А Макеты экранов из спецификации' if i==0 else 'Приложение А Продолжение')
    p=para(f'Рисунок {i+1} {caption}')
    p.paragraph_format.keep_with_next=True
    image=ROOT/'docs/source/ui_spec'/(name+'.png')
    im=Image.open(image)
    width=min(6.8,3.65*im.width/im.height)
    p=para();p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(image),width=Inches(width))

for element in [doc.element, doc.styles.element]:
    for border in list(element.iter(qn('w:pBdr'))):
        border.getparent().remove(border)
path=OUT/'ЛР2_ЭнергоУчёт.docx'
doc.save(path)
print(path)
