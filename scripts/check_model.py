"""Проверка наличия всех классов, методов и атрибутов базового PlantUML."""
import inspect
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from energy_accounting import domain, ports, storage, use_cases, ui

modules = (domain, ports, storage, use_cases, ui)
source = (Path(__file__).resolve().parents[1]/'docs/source/base_model.puml').read_text()
classes = {}
current = None
for line in source.splitlines():
    match = re.search(r'(?:abstract class|class|interface|enum)\s+(\w+)', line)
    if match:
        current = match[1]
        classes[current] = {'methods': [], 'attributes': []}
    elif current and line.strip() == '}':
        current = None
    elif current:
        method = re.search(r'\+\s*(\w+)\(', line)
        attr = re.search(r'^\s*[#-]?\s*(\w+)\s*:', line)
        if method: classes[current]['methods'].append(method[1])
        if attr: classes[current]['attributes'].append(attr[1])
errors = []
for name, spec in classes.items():
    cls = next((getattr(m, name) for m in modules if hasattr(m,name)), None)
    if cls is None:
        errors.append('Нет класса '+name)
        continue
    for method in spec['methods']:
        if not callable(getattr(cls, method, None)):
            errors.append(name+'.'+method)
    declared = set(getattr(cls, '__dataclass_fields__', {}))
    try: text = inspect.getsource(cls)
    except (TypeError, OSError): text = ''
    for attribute in spec['attributes']:
        if attribute not in declared and not re.search(r'\b'+attribute+r'\b',text):
            errors.append(name+'.'+attribute)
assert not errors, '\n'.join(errors)
print(f'PASS: {len(classes)} UML types; {sum(len(c["methods"]) for c in classes.values())} methods; {sum(len(c["attributes"]) for c in classes.values())} attributes')
