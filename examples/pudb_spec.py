"""Make fixedfieldreader specs from an FHFA Enterprise Public Use Database
(PUDB) data dictionary.

FHFA publishes each year's PUDB (https://www.fhfa.gov/data/pudb) through
2024 as a zip of fixed-width text files, one per table, with fields
separated by a space. The zip includes a data dictionary PDF that gives
each table's fields: their number, width, header name, label and values.
This script reads the dictionary (with `pdftotext` from poppler-utils)
and writes a CSV spec for each table, for
`FixedFieldReaderFactory.from_csv(path, separator=1)`. It reads the
dictionaries of the 2024 and later releases, which cover every table in one
PDF and give each field's header name; earlier releases have one PDF per
table, in a different layout.

Each spec's `na_values` are the codes the dictionary labels as missing,
not applicable, not available or unknown (e.g. "9 = Missing"), so they
are read as None. Fields whose values have decimal points (e.g. "999.00
= Not applicable") get the type "decimal". Every other field is a
string, since many are codes with leading zeros (e.g. census tracts),
except amounts (fields of 3 or more digits whose only code is all 9s, e.g.
"999999999 = Not available"), which are ints. Edit the specs to change
any of these.

Usage:

    python pudb_spec.py "2024 Enterprise PUDB Data Dictionary.pdf" specs/

writes specs/sf_nfa.csv, specs/sf_nfb.csv, ... (one per table).
"""
import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

# A table's page footer, e.g. "SF NFA        3": the fields above it belong
# to that table.
FOOTER = re.compile(r'^(?P<table>(?:SF|MF) (?:NF[A-Z]|CTF))\s+\d+\s*$')

# A field's first line: its number, width and header name, then its label.
# A row can describe several fields of the same width, e.g. "19-23  1
# race1_borr," with the other names (race2_borr, ...) on the next lines.
# Widths are whole numbers, though the 2025 dictionary prints one as "1.0".
FIELD = re.compile(
    r'^(?P<number>\d+)(?:-(?P<last>\d+))?\s+(?P<width>\d+)(?:\.0)?\s+'
    r'(?P<name>[a-z][a-z0-9_]*),?\s+(?P<rest>.*)$')

# A further header name of a row describing several fields, or the rest of
# a header name that wrapped (e.g. "county_lower_" then "ms_delta").
MORE_NAMES = re.compile(r'^\s+(?P<name>[a-z][a-z0-9_]*),?(?:\s|$)')

# The column headings line, whose "Values" and "Description" headings give
# where the values column starts and ends on that page.
HEADINGS = re.compile(r'^Field #.*\bValues\b.*\bDescription\b')

# A code and its label in the values column, e.g. "9 = Missing". A code can
# directly follow a label that runs into the column ("Institution1 = ...").
CODE = re.compile(r'(?<![\d.])(?P<code>\d+(?:\.\d+)?)\s*=\s*')

# How far left of the "Values" heading a code may start: pdftotext doesn't
# always line the column up, so codes can start a few characters early.
SLACK = 12

# An example of a value, e.g. "Example of data format: 1.7500".
EXAMPLE = re.compile(r'data format:\s*\d+\.\d+', re.IGNORECASE)

# Words that make up a label meaning missing (e.g. "Not Applicable or Not
# available"); a label with any other word (e.g. "Not applicable, not
# reported, or < 1.5") is a real value too, so it isn't treated as missing.
MISSING_WORDS = {
    'missing', 'not', 'applicable', 'available', 'reported', 'unknown', 'or',
    'and', 'n/a',
}

# Fields at least this wide whose only codes are all 9s (e.g. "999999999 =
# Not available") are amounts, such as dollars or months, so they're read as
# ints. Narrower fields with such codes are categories (e.g. "99 = Missing"
# for the debt-to-income category), and codes like census tracts have no
# all-9 code (their missing code is "000000"), so both stay strings.
MIN_INT_WIDTH = 3

# The spec columns written: what from_csv reads, then the label for people.
SPEC_COLUMNS = ['name', 'width', 'type', 'na_values', 'number', 'label']


class _Field:
    """A dictionary row being read: one field, or several of the same width
    (numbered `number` to `last`), which share a label and values.

    """
    def __init__(self, number, last, width, name, values_col, desc_col):
        self.number = number
        self.last = last
        self.width = width
        self.names = [name]
        self.label = []
        # Where the row's values start: the "Values" heading's column, or
        # the row's first code if pdftotext put it further left.
        self.values_col = values_col
        self.desc_col = desc_col
        # (code, label, column) for each value the dictionary lists; the
        # column is the label's.
        self.codes = []
        # Whether the dictionary gives an example of a decimal value.
        self.decimal_example = False

    def codes_in(self, line):
        """Return the codes in a line's values column."""
        return [
            match for match in CODE.finditer(line)
            if self.values_col - SLACK <= match.start() < self.desc_col
        ]

    def add_line(self, line, label_start=0):
        """Record a line of the row: label text left of the values, then
        the codes and examples in them.

        """
        codes = self.codes_in(line)
        if codes and not self.codes:
            self.values_col = min(self.values_col, codes[0].start())
        label = line[label_start:self.values_col]
        more = MORE_NAMES.match(label) if label_start == 0 else None
        if more and self.names[-1].endswith('_'):
            self.names[-1] += more['name']
            label = label[more.end():]
        elif more and len(self.names) < self.last - self.number + 1:
            self.names.append(more['name'])
            label = label[more.end():]
        if label.strip():
            self.label.append(label.strip())
        for match in codes:
            label = re.split(r'\s{2,}', line[match.end():self.desc_col])[0]
            self.codes.append((match['code'], label.strip(), match.end()))
        if EXAMPLE.search(line[self.values_col - SLACK:self.desc_col]):
            self.decimal_example = True

    def fields(self):
        """Return (number, name) for each field the row describes."""
        numbers = range(self.number, self.last + 1)
        if len(self.names) != len(numbers):
            sys.exit(f'field {self.number}-{self.last} has '
                     f'{len(self.names)} names: {", ".join(self.names)}')
        return list(zip(numbers, self.names, strict=True))


def dictionary_text(path):
    """Return the dictionary's text: the file itself if it's already text,
    else the PDF converted by `pdftotext -layout`.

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
                 'dictionary as text from `pdftotext -layout`')
    except subprocess.CalledProcessError as error:
        sys.exit(f'pdftotext could not read {path}: {error.stderr.strip()}')
    return result.stdout


def parse(text):
    """Return {table: [_Field, ...]} from the dictionary's text."""
    tables = {}
    pending = []
    field = None
    values_col = desc_col = None
    for line in text.splitlines():
        if HEADINGS.match(line):
            values_col = line.index('Values')
            desc_col = line.index('Description')
            continue
        footer = FOOTER.match(line)
        if footer:
            tables.setdefault(footer['table'], []).extend(pending)
            pending, field = [], None
            continue
        match = FIELD.match(line)
        if match and values_col is not None:
            number = int(match['number'])
            field = _Field(
                number, int(match['last'] or number), int(match['width']),
                match['name'], values_col, desc_col)
            field.add_line(line, match.start('rest'))
            pending.append(field)
        elif field is not None and line.strip():
            field.add_line(line)
    return tables


def _missing(label, column, desc_col):
    """Whether a code's label, which starts at `column`, means the value is
    missing.

    The label must start with words meaning missing (e.g. "Not available/Not
    applicable"), and either end there or run into the description column:
    a capitalized word starting near it (e.g. "... Not applicable Discount
    points is reported as dollars."). A capitalized word elsewhere is part
    of the label (e.g. "Not Hispanic or Latino"), which isn't missing.

    """
    words = list(re.finditer(r'[^\s,;/]+', label))
    for i, word in enumerate(words):
        if word[0].lower() not in MISSING_WORDS:
            starts_description = (
                word[0][0].isupper()
                and column + word.start() >= desc_col - SLACK)
            return i > 0 and starts_description
    return bool(words)


def spec_rows(fields):
    """Return the spec rows for a table's fields."""
    rows = []
    for field in fields:
        na_values = [
            code for code, label, column in field.codes
            if _missing(label, column, field.desc_col)
        ]
        # Codes with decimal points (e.g. "999.00 = Not applicable") make a
        # field decimal; decimals in labels (e.g. "1 = < 3.00%") don't.
        is_decimal = field.decimal_example or any(
            '.' in code for code, _, _ in field.codes)
        is_int = (
            field.width >= MIN_INT_WIDTH and field.codes
            and all(code == '9' * field.width for code, _, _ in field.codes))
        type = 'decimal' if is_decimal else 'int' if is_int else 's'
        for number, name in field.fields():
            rows.append({
                'name': name,
                'width': field.width,
                'type': type,
                'na_values': '|'.join(na_values),
                'number': number,
                'label': ' '.join(field.label),
            })
    return rows


def check(table, rows):
    """Exit if a table's fields aren't numbered 1, 2, ... in order, which
    would mean a field was missed or misread.

    """
    numbers = [row['number'] for row in rows]
    if numbers != list(range(1, len(numbers) + 1)):
        sys.exit(f'{table}: fields are numbered {numbers}, not 1 to '
                 f'{len(numbers)}; the dictionary may not have parsed')


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.split('\n\n')[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('dictionary', help='the data dictionary (PDF, or '
                        'text from pdftotext -layout)')
    parser.add_argument('outdir', type=Path, help='directory for the specs')
    args = parser.parse_args()
    tables = parse(dictionary_text(args.dictionary))
    if not tables:
        sys.exit('no tables found; is this a PUDB data dictionary from 2024 '
                 'or later? (Earlier releases have one PDF per table, in a '
                 'different layout.)')
    args.outdir.mkdir(parents=True, exist_ok=True)
    for table, fields in tables.items():
        rows = spec_rows(fields)
        check(table, rows)
        path = args.outdir / (table.lower().replace(' ', '_') + '.csv')
        with open(path, 'w', newline='', encoding='utf-8') as file:
            writer = csv.DictWriter(file, SPEC_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        width = sum(row['width'] for row in rows) + len(rows) - 1
        print(f'{path}: {len(rows)} fields, {width} bytes per line')


if __name__ == '__main__':
    main()
