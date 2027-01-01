"""Build the public WaterWatch claims register.

Reads every typed-in figure from scraper/fetch_data.py and the check results in
register/claims.json, then writes:
  site/data/register.json                         (read by site/register.html)
  site/downloads/WaterWatch-claims-register.xlsx  (download link on that page)

A claim whose figure in fetch_data.py has changed since it was checked is marked
"Needs re-check" until someone checks it again and updates claims.json.
A figure with no entry in claims.json is "Not yet checked".

Run from the repo root:  python scripts/build_register.py
Add --strict to exit with an error if anything needs re-checking.
"""
import datetime as dt
import types
import json
import os
import re
import sys

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Read the scraper's source directly (never a cached .pyc) so the register always
# reflects the file as it stands. Its fetching only runs under __main__.
_path = os.path.join(ROOT, 'scraper', 'fetch_data.py')
m = types.ModuleType('fetch_data'); m.__file__ = _path
exec(compile(open(_path, encoding='utf-8').read(), _path, 'exec'), m.__dict__)
REG = json.load(open(os.path.join(ROOT, 'register', 'claims.json'), encoding='utf-8'))

TAB = {'vancouver': 'Vancouver', 'victoria': 'Victoria', 'calgary': 'Calgary', 'edmonton': 'Edmonton', 'canmore': 'Canmore',
       'regina': 'Regina', 'winnipeg': 'Winnipeg', 'toronto': 'Toronto', 'ottawa': 'Ottawa', 'montreal': 'Montréal', 'halifax': 'Halifax',
       'nyc': 'New York'}
SKIP_KEYS = {'stations', 'dashboard', 'system_url', 'source_url', 'data_licences', 'generated_utc', 'hypothesized_triggers'}
SECTION = {'meta': 'System', 'source': 'Source water', 'storage': 'Storage', 'treatment': 'Treatment', 'restriction': 'Restrictions',
           'snowpack': 'Snowpack', 'risk': 'Risk', 'use': 'Water use', 'egress': 'Wastewater', 'reservoirs': 'Storage'}
RATINGS = ['Primary', 'Established reporting', 'Interested party', 'Unverified']
STATUSES = ['Verified', 'Corrected', 'Removed', 'Unsourced', 'Assessment', 'Needs re-check', 'Not yet checked']
# Fields that are labels, links or housekeeping dates, not claims. Left out unless a check exists for them.
LABEL_LEAVES = {'city', 'province', 'state', 'country', 'name', 'data_source', 'harbour_quality_dataset',
                'wwtp_performance_dataset', 'last_updated', 'last_verified', 'per_capita_lpd_source'}
# WaterWatch's own ratings: shown as "Assessment", not as sourced figures.
ASSESSMENT_LEAVES = {'wfi_risk', 'infrastructure_risk', 'cso_risk', 'groundwater_dependency'}


def leaf(path):
    return re.sub(r'\[.*?\]', '', path.split('.')[-1])


def is_label(path):
    parts = path.split('.')
    return leaf(path) in LABEL_LEAVES or (len(parts) > 1 and leaf(path) == 'source')


def unit_for(path, v):
    p = path.lower()
    for k, u in [('_ml_day', 'ML/day'), ('lpd', 'L/person/day'), ('_pct', '%'), ('pct_of', '%'), ('dam3', 'dam³'),
                 ('population', 'people'), ('fine_cad', 'CAD'), ('_bg', 'billion US gal'), ('_mgd', 'million US gal/day')]:
        if k in p:
            return u
    if isinstance(v, bool):
        return 'yes/no'
    if re.search(r'(date|verified|updated)$', p):
        return 'date'
    return 'text' if isinstance(v, str) else ''


def walk(o, path=''):
    """Yield (path, value) for every typed-in figure in a city's config."""
    if isinstance(o, dict):
        for k, v in o.items():
            if k.startswith('_') or k in SKIP_KEYS:
                continue
            yield from walk(v, f'{path}.{k}' if path else k)
    elif isinstance(o, list):
        if all(not isinstance(x, (dict, list)) for x in o):
            if o:
                yield path, '; '.join(map(str, o))
        else:
            for i, x in enumerate(o):
                label = x.get('name', i) if isinstance(x, dict) else i
                yield from walk({k: v for k, v in x.items() if k != 'name'} if isinstance(x, dict) else x, f'{path}[{label}]')
    elif not (o is None or o == '' or (o is False and 'fluorid' not in path)):
        yield path, o


def label(path):
    parts = path.split('.')
    return ' › '.join(p.replace('_', ' ') for p in parts[1:]) or parts[0]


def show(v):
    return ('Yes' if v else 'No') if isinstance(v, bool) else v


# ---------- assemble rows
rows_by_city, rechecks, orphans = {}, [], []
for city, tab in TAB.items():
    entry = REG['cities'].get(city, {'claims': {}, 'page_only': []})
    checked = entry.get('claims', {})
    current = dict(walk(m.CITIES[city]))
    rows = []
    for path, v in current.items():
        if path not in checked and is_label(path):
            continue
        row = {'section': SECTION.get(path.split('.')[0], path.split('.')[0].title()), 'claim': label(path),
               'value': show(v), 'unit': unit_for(path, v), 'as_of': '', 'source': '', 'url': '',
               'rating': 'Unverified', 'status': 'Not yet checked', 'notes': '', 'checked_on': '', 'path': path}
        c = checked.get(path)
        if not c and leaf(path) in ASSESSMENT_LEAVES:
            row.update({'status': 'Assessment', 'rating': '', 'notes': "WaterWatch's own rating, not a sourced figure."})
        if c:
            row.update({k: c.get(k, row[k]) for k in ('value', 'unit', 'as_of', 'source', 'url', 'rating', 'status', 'notes', 'checked_on')})
            if c.get('checked_figure', '') != str(v):
                row['notes'] = (f'Figure changed since it was checked on {c.get("checked_on", "?")}: '
                                f'was "{c.get("checked_figure", "")}", now "{v}". ' + row['notes']).strip()
                row['value'] = show(v)
                row['status'] = 'Needs re-check'
                rechecks.append((tab, path, c.get('checked_figure', ''), v))
        rows.append(row)
    for path, c in checked.items():
        if path not in current and c.get('status') != 'Removed':
            orphans.append((tab, path))
    for x in entry.get('page_only', []):
        rows.append({**{k: '' for k in ('as_of', 'source', 'url', 'notes', 'checked_on')}, **x, 'path': ''})
    rows_by_city[city] = rows

today = dt.date.today().isoformat()
summary = []
for city, rows in rows_by_city.items():
    counts = {s: sum(r['status'] == s for r in rows) for s in STATUSES}
    summary.append({'city': city, 'name': TAB[city], 'claims': len(rows), **counts})

os.makedirs(os.path.join(ROOT, 'site', 'data'), exist_ok=True)
json.dump({'built': today, 'statuses': STATUSES, 'ratings': RATINGS, 'summary': summary,
           'cities': {c: {'name': TAB[c], 'rows': [{k: v for k, v in r.items() if k != 'path'} for r in rows]}
                      for c, rows in rows_by_city.items()}},
          open(os.path.join(ROOT, 'site', 'data', 'register.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)

# ---------- spreadsheet
F = 'Arial'
hdr_font = Font(name=F, bold=True, color='FFFFFF'); hdr_fill = PatternFill('solid', start_color='1F3A5F')
body = Font(name=F, size=10); bold = Font(name=F, bold=True)
link = Font(name=F, size=10, color='0563C1', underline='single')
border = Border(bottom=Side(style='thin', color='D0D7DE'))
FILL = {'Verified': 'E3F1E6', 'Corrected': 'FFF4D6', 'Removed': 'F3E3E3', 'Unsourced': 'F8D7DA', 'Assessment': 'E8EEF4', 'Needs re-check': 'FFD8A8'}
COLS = ['Section', 'Claim', 'Value', 'Unit', 'Date (as of)', 'Source', 'URL', 'Rating', 'Status', 'Notes', 'Checked on']
KEYS = ['section', 'claim', 'value', 'unit', 'as_of', 'source', 'url', 'rating', 'status', 'notes', 'checked_on']
WIDTH = [14, 38, 34, 14, 14, 38, 40, 20, 16, 48, 12]

wb = Workbook()
wb.calculation.fullCalcOnLoad = True
rd = wb.active; rd.title = 'Read me'
for i, (t, f) in enumerate([
    ('WaterWatch claims register', Font(name=F, bold=True, size=14)),
    (f'Built {today} from the WaterWatch repository. Every typed-in figure on waterwatch.criticalto.ca, one tab per city. '
     'Live river flows from Environment Canada and USGS are fetched automatically and are not listed.', body),
    ('This file is generated. To change a check, edit register/claims.json in the repository; the spreadsheet and the public page rebuild on their own.', body),
    ('', body),
    ('Rating', bold),
    ('Primary: the operator or regulator itself (city, utility, government agency).', body),
    ('Established reporting: major news or trade press, named.', body),
    ('Interested party: a claim by a party with a stake; attributed on the site, never stated as fact.', body),
    ('Unverified: no source yet; shown in red on the site.', body),
    ('', body),
    ('Status', bold),
    ('Verified: matches the source. Corrected: was wrong on the site and has been fixed. Removed: taken off the site because it '
     'could not be supported. Unsourced: still on the site, no source found yet. Needs re-check: the figure changed after it '
     'was checked. Assessment: WaterWatch\'s own rating (such as wildfire or infrastructure risk), not a sourced figure. '
     'Not yet checked: still to review. Labels, links and housekeeping dates are not listed.', body),
    ('', body),
    ('Source rule: blogs, aggregators, Wikipedia and unnamed trackers can point to a source but are never the source.', body),
], 1):
    c = rd.cell(row=i, column=1, value=t); c.font = f; c.alignment = Alignment(wrap_text=True, vertical='top')
rd.column_dimensions['A'].width = 120

sm = wb.create_sheet('Summary')
sm.append(['City', 'Claims'] + STATUSES + ['Share checked'])
for c in sm[1]:
    c.font = hdr_font; c.fill = hdr_fill
for city, tab in TAB.items():
    ws = wb.create_sheet(tab)
    ws.append(COLS)
    for c in ws[1]:
        c.font = hdr_font; c.fill = hdr_fill; c.alignment = Alignment(wrap_text=True, vertical='center')
    for r in rows_by_city[city]:
        ws.append([r.get(k, '') for k in KEYS])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.font = body; c.alignment = Alignment(wrap_text=True, vertical='top'); c.border = border
        if row[6].value:
            row[6].hyperlink = row[6].value; row[6].font = link
        if row[8].value in FILL:
            row[8].fill = PatternFill('solid', start_color=FILL[row[8].value])
    for i, w in enumerate(WIDTH, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'C2'; ws.auto_filter.ref = f'A1:K{ws.max_row}'
    n = ws.max_row + 200
    for col, opts in (('H', RATINGS), ('I', STATUSES)):
        dv = DataValidation(type='list', formula1='"' + ','.join(opts) + '"', allow_blank=True); dv.add(f'{col}2:{col}{n}')
        ws.add_data_validation(dv)
    q = f"'{tab}'" if ' ' in tab else tab
    r = sm.max_row + 1
    last_col = get_column_letter(2 + len(STATUSES))  # "Not yet checked" column
    sm.append([tab, f'=COUNTA({q}!B2:B{n})'] + [f'=COUNTIF({q}!I2:I{n},"{s}")' for s in STATUSES]
              + [f'=IFERROR(1-({last_col}{r}+{get_column_letter(1 + len(STATUSES))}{r})/B{r},0)'])
last = sm.max_row
ncol = 3 + len(STATUSES)
sm.append(['All cities'] + [f'=SUM({get_column_letter(c)}2:{get_column_letter(c)}{last})' for c in range(2, ncol)]
          + [f'=IFERROR(1-({get_column_letter(ncol - 1)}{last + 1}+{get_column_letter(ncol - 2)}{last + 1})/B{last + 1},0)'])
for row in sm.iter_rows(min_row=2):
    for c in row:
        c.font = body
    row[-1].number_format = '0%'
for c in sm[sm.max_row]:
    c.font = bold
for i, w in enumerate([16, 10, 10, 11, 10, 11, 12, 15, 15, 13], 1):
    sm.column_dimensions[get_column_letter(i)].width = w

os.makedirs(os.path.join(ROOT, 'site', 'downloads'), exist_ok=True)
wb.save(os.path.join(ROOT, 'site', 'downloads', 'WaterWatch-claims-register.xlsx'))

# ---------- report
lines = [f'Claims register built {today}: {sum(s["claims"] for s in summary)} claims.']
if rechecks:
    lines.append(f'\n{len(rechecks)} figure(s) changed since they were checked (now "Needs re-check"):')
    lines += [f'- {t}: {p} was "{a}", now "{b}"' for t, p, a, b in rechecks]
if orphans:
    lines.append(f'\n{len(orphans)} checked figure(s) no longer in fetch_data.py; mark them Removed or update the path in claims.json:')
    lines += [f'- {t}: {p}' for t, p in orphans]
report = '\n'.join(lines)
print(report)
if os.environ.get('GITHUB_STEP_SUMMARY'):
    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as fh:
        fh.write(report.replace('\n- ', '\n* ') + '\n')
if '--strict' in sys.argv and (rechecks or orphans):
    sys.exit(1)
