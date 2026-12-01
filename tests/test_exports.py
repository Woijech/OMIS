import tempfile
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from energy_accounting.domain import EnergyType, Meter, Report
from energy_accounting.exporting import export_report


class Meters:
    def findById(self, id):
        return Meter(id, 1, EnergyType.ELECTRICITY, '=SUM(A1:A2)<тест>')


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name)
        self.report = Report([], Decimal('1'), None, 1, datetime(2026,11,1), datetime(2026,12,1),
            Decimal(10), Decimal(5), Decimal('2.40'),
            [{'date':datetime(2026,11,10), 'day':Decimal(10), 'night':Decimal(5), 'cost':Decimal('2.40')}])

    def tearDown(self): self.temp.cleanup()

    def test_xlsx_literal_strings_and_numbers(self):
        path = self.path/'test.xlsx'
        export_report(path,[self.report],Meters())
        with ZipFile(path) as z:
            for name in z.namelist(): ET.fromstring(z.read(name))
            tree = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
            ns = {'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
            self.assertFalse(tree.findall('.//s:f',ns))
            self.assertEqual(tree.find('.//s:c[@r="B2"]/s:is/s:t',ns).text,'=SUM(A1:A2)<тест>')
            self.assertEqual(tree.find('.//s:c[@r="F2"]/s:v',ns).text,'2.40')
            summary = ET.fromstring(z.read('xl/worksheets/sheet2.xml'))
            self.assertEqual(summary.find('.//s:c[@r="F3"]/s:v',ns).text,'2.40')

    def test_admin_export_omits_meter_serials(self):
        path = self.path/'admin.csv'
        export_report(path, [self.report], Meters(), anonymized=True)
        content = path.read_text(encoding='utf-8-sig')
        self.assertNotIn('SUM(', content)
        self.assertIn('2026-11-10;;Электричество;10;5;2.40',content)

    def test_csv_excel_injection_guard(self):
        path = self.path/'test.csv'
        export_report(path,[self.report],Meters())
        content = path.read_text(encoding='utf-8-sig')
        self.assertIn("'=SUM(A1:A2)<тест>",content)
        self.assertIn('2.40',content)

    def test_pdf(self):
        try: import reportlab
        except ImportError: self.skipTest('Для проверки PDF установите requirements.txt')
        path = self.path/'test.pdf'
        export_report(path,[self.report],Meters())
        self.assertTrue(path.read_bytes().startswith(b'%PDF-'))
        self.assertGreater(path.stat().st_size, 1000)


if __name__ == '__main__': unittest.main()
