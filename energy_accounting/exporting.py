from __future__ import annotations

import csv
import re
from datetime import timedelta
from pathlib import Path
from decimal import Decimal
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from .domain import DomainError


HEADERS = ['Дата', 'Счётчик', 'Ресурс', 'День / расход', 'Ночь / расход', 'Стоимость BYN']
SUMMARY_HEADERS = ['Ресурс', 'Расход', 'Единица', 'Среднее за день', 'К прошлому периоду (%)', 'Начислено (BYN)']


def export_rows(reports, meterRepo, anonymized=False):
    rows = []
    grouped = {}
    for report in reports:
        meter = meterRepo.findById(report.meterId)
        for row in report.rows:
            date = row['date'].strftime('%Y-%m-%d' if anonymized else '%Y-%m-%d %H:%M')
            if not anonymized:
                rows.append([date, meter.serialNumber, meter.energyType.label, row['day'], row['night'],
                             row['cost'].quantize(Decimal('.01'))])
                continue
            key = (date, '' if anonymized else meter.serialNumber, meter.energyType.label)
            totals = grouped.setdefault(key, [Decimal(0), Decimal(0), Decimal(0)])
            for i, field in enumerate(('day', 'night', 'cost')):
                totals[i] += row[field]
    return rows if not anonymized else [
        [*key, day, night, cost.quantize(Decimal('.01'))]
        for key, (day, night, cost) in sorted(grouped.items())
    ]


def report_summary(reports, meterRepo):
    groups = {}
    for report in reports:
        typ = meterRepo.findById(report.meterId).energyType
        groups.setdefault(typ, []).append(report)
    summary = {}
    for typ, items in groups.items():
        consumed = sum((r.totalDay+r.totalNight for r in items), Decimal(0))
        previous = sum(r.previousTotal for r in items)
        cost = sum((row['cost'] for r in items for row in r.rows), Decimal(0))
        summary[typ] = (consumed, sum(r.averageDaily for r in items).quantize(Decimal('.01')),
                        ((consumed-previous)/previous*100).quantize(Decimal('.1')) if previous else None,
                        cost.quantize(Decimal('.01')))
    return summary


def export_report(path, reports, meterRepo, *, period=None, anonymized=False):
    path = Path(path)
    rows = export_rows(reports, meterRepo, anonymized)
    summary = [[typ.label, used, typ.unit, average, comparison, cost]
               for typ, (used, average, comparison, cost) in report_summary(reports, meterRepo).items()]
    if period is None and reports:
        period = reports[0].start, reports[0].end
    title = (f'Период с {period[0]:%d.%m.%Y} по {(period[1]-timedelta(microseconds=1)):%d.%m.%Y}'
             if period and all(period) else '')
    note = 'Пиковые часы можно определить по почасовым показаниям.'
    suffix = path.suffix.lower()
    if suffix == '.csv':
        with path.open('w', encoding='utf-8-sig', newline='') as file:
            writer = csv.writer(file, delimiter=';')
            writer.writerow(HEADERS)
            for row in rows:
                writer.writerow([("'"+v if v.startswith(('=', '+', '-', '@', '\t', '\r')) else v)
                                 if isinstance(v, str) else v for v in row])
    elif suffix == '.xlsx':
        write_xlsx(path, rows, summary, title, note)
    elif suffix == '.pdf':
        write_pdf(path, rows, summary, title, note)
    else:
        raise DomainError('Выберите расширение .pdf, .xlsx или .csv.')


def worksheet(rows):
    xml_rows = []
    for i, row in enumerate(rows, 1):
        cells = []
        for j, v in enumerate(row):
            ref = f'{chr(65+j)}{i}'
            if isinstance(v, Decimal):
                cells.append(f'<c r="{ref}" t="n"><v>{v}</v></c>')
            else:
                text = escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', '—' if v is None else str(v)))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{text}</t></is></c>')
        xml_rows.append(f'<row r="{i}">{"".join(cells)}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<cols><col min="1" max="3" width="26" customWidth="1"/>'
             '<col min="4" max="6" width="20" customWidth="1"/></cols>'
             f'<sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
def write_xlsx(path, rows, summary, title, note):
    with ZipFile(path, 'w', ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Потребление" sheetId="1" r:id="rId1"/><sheet name="Итоги" sheetId="2" r:id="rId2"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/></Relationships>')
        z.writestr('xl/worksheets/sheet1.xml', worksheet([HEADERS, *rows]))
        z.writestr('xl/worksheets/sheet2.xml', worksheet([[title], SUMMARY_HEADERS, *summary, [], [note]]))


def write_pdf(path, rows, summary, title, note):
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
    if title:
        elements.append(Paragraph(title, style))
    for data, headers, widths, empty in (
            (summary, SUMMARY_HEADERS, [98, 75, 58, 84, 98, 94], 'Счётчики для выбранных ресурсов отсутствуют.'),
            (rows, HEADERS, [94, 87, 90, 74, 74, 88], 'За выбранный период новых показаний нет.')):
        elements.append(Spacer(1, 12))
        if not data:
            elements.append(Paragraph(empty, style))
            continue
        table_rows = [[Paragraph(escape('—' if v is None else str(v)), style) for v in row]
                      for row in [headers, *data]]
        table = Table(table_rows, repeatRows=1, colWidths=widths)
        table.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2e8f0')),
                              ('GRID', (0, 0), (-1, -1), .4, colors.HexColor('#d9d9d9')),
                              ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                              ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
        elements.append(table)
    elements.extend([Spacer(1, 12), Paragraph(note, style)])
    SimpleDocTemplate(str(path), pagesize=(595.28, 841.89), leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40).build(elements)
