from datetime import timedelta
from decimal import Decimal

from .html import e, money

MONTHS_RU=('Январь','Февраль','Март','Апрель','Май','Июнь','Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь')


def bar_chart(title, labels, current, previous=None, unit='BYN'):
    if not any(current) and not any(previous or []):
        return f'<section class="chart-panel"><div class="chart-empty">{e(title)}</div></section>'
    series = [('Текущий период', current, '#2563eb')]
    if previous is not None:
        series.append(('Прошлый период', previous, '#9caecc'))
    legend = ''.join(
        f'<span><i style="background:{color}"></i>{e(label)}</span>' for label, _, color in series
    ) if previous is not None else ''
    max_value = max(max(values, default=0) for _, values, _ in series)
    left, right, bottom = 68, 953, 170
    step = (right - left) / len(labels)
    bar_width = min(36, step * .7 / len(series))
    ticks = []
    bars = []
    for fraction in (0, Decimal('.5'), 1):
        y = bottom - 140 * float(fraction)
        ticks.append(f'<line x1="{left}" y1="{y}" x2="{right}" y2="{y}"/>'
                     f'<text x="{left-8}" y="{y+4}" text-anchor="end">{money(max_value*fraction)}</text>')
    for i, label in enumerate(labels):
        x = left + (i+.5) * step
        if label:
            ticks.append(f'<text x="{x:.1f}" y="{bottom+21}" text-anchor="middle">{e(label)}</text>')
        for j, (name, values, color) in enumerate(series):
            value = values[i] if i < len(values) else 0
            if value:
                h = 140 * float(value / max_value)
                bar_x = x + (j-len(series)/2) * bar_width
                bars.append(f'<rect x="{bar_x:.1f}" y="{bottom-h:.1f}" width="{bar_width-1:.1f}" height="{h:.1f}" fill="{color}" rx="2">'
                            f'<title>{e(name)} · {money(value)} {e(unit)}</title></rect>')
    return (f'<section class="chart-panel"><div class="panel-title">{e(title)} <span>({e(unit)})</span></div>'
            f'<div class="chart-legend">{legend}</div><div class="chart-scroll"><svg viewBox="0 0 960 200" '
            f'role="img" aria-label="{e(title)}">{"".join(ticks+bars)}</svg></div></section>')


def period_series(rows, start, end, window, value):
    if window == 'year':
        result = [Decimal(0)] * 12
        for row in rows:
            result[row['date'].month-1] += value(row)
        return result
    result = [Decimal(0)] * (end-start).days
    for row in rows:
        result[(row['date'].date()-start.date()).days] += value(row)
    return result


def period_labels(start, count, window):
    if window == 'year':
        return [name[:3].lower() for name in MONTHS_RU]
    if window == 'month':
        return [str(i+1) if i == 0 or (i+1) % 5 == 0 else '' for i in range(count)]
    return [(start+timedelta(days=i)).strftime('%d.%m') for i in range(count)]
