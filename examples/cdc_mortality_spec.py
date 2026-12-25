"""Make a fixedfieldreader spec from a CDC/NCHS mortality multiple
cause-of-death record layout.

NCHS publishes each year's mortality public use file
(https://www.cdc.gov/nchs/nvss/mortality_public_use_data.htm) as fixed-width
text, with a record layout PDF giving each field's tape location (first and
last positions), size and item name, followed by its codes. This script
reads the layout (with `pdftotext` from poppler-utils) and writes a CSV spec
with each field's positions, for `FixedFieldReaderFactory.from_csv(path)`.

- **Names:** made from the items, e.g. "Detail Age" becomes "detail_age",
  and "358 Cause Recode" becomes "cause_recode_358". An item that repeats
  (e.g. "1st Condition", in both the entity-axis and record-axis
  conditions) is named after its group ("record_axis_conditions_1").
- **Missing values:** codes labeled unknown, not stated or not specified
  (e.g. "9 ... Unknown", "52 ... Age not stated") are the spec's
  `na_values`, so they're read as None.
- **Types:** every field is a string, since most are codes; edit the spec
  to change that, or override types in `from_csv`.
- **Skipped:** groups of fields (items in capitals, e.g. "EDUCATION") and
  reserved positions.
- **Typos:** if a field's location and size disagree (the 2016 layout has
  "419-433  5  16th Condition"), the size wins, with a warning.

Usage:

    python cdc_mortality_spec.py Multiple_Cause_Record_Layout_2016.pdf mort2016.csv
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

# A field's line: its tape location (one position, or first-last), size and
# item name.
ENTRY = re.compile(
    r'^(?P<start>\d+)(?:\s*-\s*(?P<end>\d+))?\s+(?P<size>\d+)\s+'
    r'(?P<item>\S.*?)\s*$')

# A code's line, e.g. "      9       ...    Unknown".
VALUE = re.compile(r'^\s+(?P<code>\S+)\s+(?:\.\.\.|…)\s+(?P<label>\S.*?)\s*$')

# Labels meaning a value is missing: ending in one of these, without other
# categories mixed in (e.g. "Under 1 hour (includes not stated hours and
# minutes)" or "Age 1 year and over or not stated" are real categories).
MISSING = re.compile(r'(?:^|\s)(?:unknown|not stated|not specified)$',
                     re.IGNORECASE)
NOT_MISSING = re.compile(r'\(|\bincludes\b|\bor\b|\band\b', re.IGNORECASE)

# A code, or a range of codes (e.g. "996-999"); "Blank" isn't a code, since
# a blank field is read as '' or None anyway.
CODE = re.compile(r'^(?P<first>[0-9A-Z]+)(?:-(?P<last>[0-9]+))?$')

# The most codes a range is expanded to; longer ranges are skipped.
MAX_RANGE = 100

# Ordinals in item names, e.g. "1st Condition".
ORDINAL = re.compile(r'\b(\d+)(?:st|nd|rd|th)\b')

# The spec columns written: what from_csv reads, then the item for people.
SPEC_COLUMNS = ['name', 'start', 'end', 'type', 'na_values', 'item']


class _Entry:
    """A field or group of fields in the layout."""
    def __init__(self, start, end, item, group):
        self.start = start
        self.end = end
        self.item = item
        self.group = group
        self.na_values = []


def layout_text(path):
    """Return the layout's text: the file itself if it's already text, else
    the PDF converted by `pdftotext -layout`.

    """
    path = Path(path)
    if path.suffix.lower() == '.txt':
        return path.read_text(encoding='utf-8')
    try:
        result = subprocess.run(
            ['pdftotext', '-layout', str(path), '-'],
            capture_output=True, check=True, text=True)
    except FileNotFoundError:
        sys.exit('pdftotext not found: install poppler-utils, or pass the '
                 'layout as text from `pdftotext -layout`')
    except subprocess.CalledProcessError as error:
        sys.exit(f'pdftotext could not read {path}: {error.stderr.strip()}')
    return result.stdout


def _codes(code):
    """Return the codes a value line gives: one, or each in a range of
    numbers (keeping their width, e.g. "096-099"). "Blank" gives none.

    """
    match = CODE.match(code)
    if not match:
        return []
    if not match['last']:
        return [code]
    first, last = match['first'], match['last']
    if not first.isdigit() or int(last) - int(first) >= MAX_RANGE:
        return []
    return [str(n).zfill(len(first)) for n in range(int(first), int(last) + 1)]


def _is_group(item):
    letters = [c for c in item if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def parse(text):
    """Return the layout's fields, as `_Entry`s, in order."""
    fields = []
    group = None
    entry = None
    last_start = 0
    for line in text.splitlines():
        match = ENTRY.match(line)
        if match:
            start = int(match['start'])
            size = int(match['size'])
            item = match['item']
            if start < last_start:
                # The code tables after the layout (e.g. "004  1  Malignant
                # neoplasms") also look like entries; the layout has ended.
                break
            last_start = start
            entry = None
            end = int(match['end'] or start)
            if item.endswith('- Con.') or item.lower().startswith('reserved'):
                continue
            if _is_group(item):
                group = (start, end, item)
                continue
            if end - start + 1 != size:
                print(f'warning: "{item}" is at {start}-{end} but {size} '
                      f'bytes long; using {start}-{start + size - 1}',
                      file=sys.stderr)
                end = start + size - 1
            in_group = group if group and group[0] <= start <= group[1] else None
            entry = _Entry(start, end, item, in_group and in_group[2])
            fields.append(entry)
            continue
        value = VALUE.match(line)
        if entry is not None and value:
            label = value['label']
            if MISSING.search(label) and not NOT_MISSING.search(label):
                entry.na_values.extend(_codes(value['code']))
    return fields


def snake(text):
    """Return text as a snake_case name, with ordinals as numbers and a
    leading number moved to the end ("358 Cause Recode" ->
    "cause_recode_358").

    """
    text = ORDINAL.sub(r'\1', text.split(',')[0])
    text = re.sub(r'[’\']', '', text)
    words = re.findall(r'[a-z0-9]+', text.lower())
    if words and words[0].isdigit():
        words = words[1:] + words[:1]
    return '_'.join(words)


def names(fields):
    """Return a name for each field, made from its item and, for items that
    repeat, its group.

    """
    base = [snake(field.item) for field in fields]
    counts = {name: base.count(name) for name in base}
    result = []
    for field, name in zip(fields, base, strict=True):
        if counts[name] > 1 and field.group:
            group = snake(field.group)
            stem, _, number = name.rpartition('_')
            if number.isdigit() and group.split('_')[-1].startswith(stem):
                # "1st Condition" in "RECORD-AXIS CONDITIONS".
                name = f'{group}_{number}'
            else:
                name = f'{group}_{name}'
        result.append(name)
    duplicates = sorted({name for name in result if result.count(name) > 1})
    if duplicates:
        sys.exit(f'fields have the same names: {", ".join(duplicates)}')
    return result


def spec_rows(fields):
    """Return the spec rows for the layout's fields."""
    return [
        {
            'name': name,
            'start': field.start,
            'end': field.end,
            'type': 's',
            'na_values': '|'.join(field.na_values),
            'item': field.item,
        }
        for field, name in zip(fields, names(fields), strict=True)
    ]


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.split('\n\n')[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('layout', help='the record layout (PDF, or text '
                        'from pdftotext -layout)')
    parser.add_argument('spec', type=Path, help='the CSV spec to write')
    args = parser.parse_args()
    fields = parse(layout_text(args.layout))
    if not fields:
        sys.exit('no fields found; is this a mortality record layout?')
    rows = spec_rows(fields)
    args.spec.parent.mkdir(parents=True, exist_ok=True)
    with open(args.spec, 'w', newline='', encoding='utf-8') as file:
        writer = csv.DictWriter(file, SPEC_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f'{args.spec}: {len(rows)} fields, ending at position '
          f'{rows[-1]["end"]}')


if __name__ == '__main__':
    main()
