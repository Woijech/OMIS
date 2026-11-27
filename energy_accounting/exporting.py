from __future__ import annotations

import csv
import re
from pathlib import Path
from decimal import Decimal
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from .domain import DomainError


HEADERS = ['Дата', 'Счётчик', 'Ресурс', 'День / расход', 'Ночь / расход', 'Стоимость BYN']


def export_rows(reports, meterRepo):
    result = []
    for report in reports:
        meter = meterRepo.findById(report.meterId)
        for row in report.rows:
            result.append([row['date'].strftime('%Y-%m-%d %H:%M'), meter.serialNumber,
                           meter.energyType.label, row['day'], row['night'], row['cost'].quantize(Decimal('.01'))])
    return result


def export_report(path, reports, meterRepo):
    path = Path(path)
    rows = export_rows(reports, meterRepo)
    suffix = path.suffix.lower()
    if suffix == '.csv':
        with path.open('w', encoding='utf-8-sig', newline='') as file:
            writer = csv.writer(file, delimiter=';')
            writer.writerow(HEADERS)
            for row in rows:
                writer.writerow([("'"+v if v.startswith(('=', '+', '-', '@', '\t', '\r')) else v)
                                 if isinstance(v, str) else v for v in row])
    elif suffix == '.xlsx':
        write_xlsx(path, rows)
    elif suffix == '.pdf':
        write_pdf(path, rows, reports)
    else:
        raise DomainError('Выберите расширение .pdf, .xlsx или .csv.')


def write_xlsx(path, rows):
    numeric_columns = {3, 4, 5}
    xml_rows = []
    for i, row in enumerate([HEADERS, *rows], 1):
        cells = []
        for j, v in enumerate(row):
            ref = f'{chr(65+j)}{i}'
            if i > 1 and j in numeric_columns:
                cells.append(f'<c r="{ref}" t="n"><v>{v}</v></c>')
            else:
                text = escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', str(v)))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>')
        xml_rows.append(f'<row r="{i}">{"".join(cells)}</row>')
    sheet = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<cols><col min="1" max="3" width="26" customWidth="1"/>'
             '<col min="4" max="6" width="20" customWidth="1"/></cols>'
             f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
    with ZipFile(path, 'w', ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Потребление" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', sheet)


def write_pdf(path, rows, reports):
    try:
        from reportlab.lib import colors
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    except ImportError:
        raise DomainError('Для PDF установите зависимости: python -m pip install -r requirements.txt') from None
    font_paths = [Path(__file__).parent / 'assets' / 'DroidSans.ttf',
                  Path('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'),
                  Path('/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf')]
    font = next((p for p in font_paths if p.exists()), None)
    if font is None:
        raise DomainError('Не найден шрифт DroidSans.ttf для PDF.')
    pdfmetrics.registerFont(TTFont('EnergySans', str(font)))
    style = ParagraphStyle('body', fontName='EnergySans', fontSize=9, leading=13)
    heading = ParagraphStyle('heading', parent=style, fontSize=16, leading=22, spaceAfter=12)
    elements = [Paragraph('Отчёт о потреблении ресурсов', heading)]
    if reports:
        elements.append(Paragraph(f'Период с {reports[0].start:%d.%m.%Y} до {reports[0].end:%d.%m.%Y} (конец не включён)', style))
    elements.append(Spacer(1, 12))
    table_rows = [[Paragraph(escape(str(v)), style) for v in row] for row in [HEADERS, *rows]]
    table = Table(table_rows, repeatRows=1, colWidths=[94, 87, 90, 74, 74, 88])
    table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2e8f0')),
                              ('GRID', (0, 0), (-1, -1), .4, colors.HexColor('#d9d9d9')),
                              ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                              ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
    elements.extend([table, Spacer(1, 12), Paragraph('Расход относится к периоду, в котором внесено конечное показание интервала. Первый ввод задаёт начальные значения. Почасовая нагрузка по этим данным не определяется.', style)])
    SimpleDocTemplate(str(path), pagesize=(595.28, 841.89), leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40).build(elements)
