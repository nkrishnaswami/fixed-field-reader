"""Make fixedfieldreader specs from an FHFA Enterprise Public Use Database
(PUDB) data dictionary.

FHFA publishes each year's PUDB (https://www.fhfa.gov/data/pudb) as a zip
of fixed-width text files, one per table, with fields separated by a space.
The zip includes the data dictionary, which gives each table's fields: their
number, width, label and values. This script reads dictionaries (with
`pdftotext` from poppler-utils) and writes a CSV spec for each table, for
`FixedFieldReaderFactory.from_csv(path, separator=1)`.

- **2024 and later:** one PDF covers every table, and gives each field's
  header name (e.g. "rate_orig"), which the spec uses.
- **Earlier releases** (at least 2018 to 2023) have one PDF per table, which
  give only labels, so the spec's names are made from them: "Interest Rate
  at Origination" is "interest_rate_at_origination", "Debt-to-Income (DTI)
  Ratio" is "dti_ratio", and a row of several fields, like "19-23 Borrower
  Race", is "borrower_race_1" to "borrower_race_5". Pass all of a release's
  PDFs at once.

Tables are named as in the 2024 dictionary: "sf_nfa" for the single-family
National File A, "sf_ctf" for its Census Tract File, "mf_nfp" and "mf_nfu"
for the multifamily National File's property-level and unit class-level
data, and so on.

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
    python pudb_spec.py 2023_*.pdf specs/

write specs/sf_nfa.csv, specs/sf_nfb.csv, ... (one per table).
"""
import argparse
import csv
import itertools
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

# A field's first line in dictionaries before 2024, which have no header
# names: its number (or numbers), width, then its label. The number is near
# the start of the line, unlike numbers in the other columns.
UNNAMED_FIELD = re.compile(
    r'^\s{0,10}(?P<number>\d+)(?:-(?P<last>\d+))?\s+(?P<width>\d+)(?:\.0)?\s+'
    r'(?P<rest>\S.*)$')

# The page titles of dictionaries before 2024, one per table: the properties
# ("Single-Family Properties", "Single-Family High-Cost Securitized
# Mortgages") and the file ("National File A", "Census Tract File",
# "National File--Unit Class-Level Data").
TITLE_PROPERTIES = re.compile(
    r'^\s*(?P<properties>Single-Family|Multifamily)\b', re.IGNORECASE)
TITLE_FILE = re.compile(
    r'^\s*(?:(?P<ctf>Census Tract File)|National File'
    r'(?: (?P<letter>[A-Z])|--(?P<level>Property|Unit Class)-Level Data))\s*$',
    re.IGNORECASE)

# A page number, at the end of each page of dictionaries before 2024, and
# the last of the next page's titles (whose column headings, if any, follow).
PAGE = re.compile(r'^\s+Page \d+\s*$')
TITLES_END = re.compile(r'^\s*RELEASE OF \d{4} DATA\s*$', re.IGNORECASE)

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
    'and', 'n/a', 'code',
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
        # The header names, or None if the dictionary has none (before 2024).
        self.names = [name] if name else None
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
        # Whether more label lines can follow, and whether the last line
        # had none: in dictionaries before 2024, a label ends at a blank line
        # or page break, and a label line after a gap may be the next row's.
        self.label_open = True
        self.after_gap = False

    def label_text(self, line):
        """Return the label text in a line after a row's first."""
        return line[:self.values_col].strip()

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
        more = (MORE_NAMES.match(label)
                if label_start == 0 and self.names else None)
        if more and self.names[-1].endswith('_'):
            self.names[-1] += more['name']
            label = label[more.end():]
        elif more and len(self.names) < self.last - self.number + 1:
            self.names.append(more['name'])
            label = label[more.end():]
        if label.strip() and self.label_open:
            self.label.append(label.strip())
        self.after_gap = not label.strip()
        for match in codes:
            label = re.split(r'\s{2,}', line[match.end():self.desc_col])[0]
            self.codes.append((match['code'], label.strip(), match.end()))
        if EXAMPLE.search(line[self.values_col - SLACK:self.desc_col]):
            self.decimal_example = True

    def fields(self):
        """Return (number, name) for each field the row describes."""
        numbers = range(self.number, self.last + 1)
        if self.names is None:
            label = ' '.join(self.label)
            if len(numbers) > 1:
                # "Borrower Race 1-5": the fields are numbered anyway.
                label = re.sub(r'\s+\d+-\d+$', '', label)
            name = _name(label)
            if len(numbers) == 1:
                return [(self.number, name)]
            return [(number, f'{name}_{i}')
                    for i, number in enumerate(numbers, 1)]
        if len(self.names) != len(numbers):
            sys.exit(f'field {self.number}-{self.last} has '
                     f'{len(self.names)} names: {", ".join(self.names)}')
        return list(zip(numbers, self.names, strict=True))


def _name(label):
    """Make a header name from a field's label, for dictionaries without
    them: the label up to any comma, with acronyms in parentheses replacing
    what they stand for and other parentheses dropped, in snake case, with
    a leading number moved to the end.

    "Loan-to-Value Ratio (LTV) at Origination, or Combined LTV" is
    "ltv_at_origination", "Borrower's (or Borrowers') Annual Income" is
    "borrowers_annual_income", and "2020 Census Tract - Percent Minority"
    is "census_tract_percent_minority_2020".

    """
    words = []
    for token in re.findall(r'\([^)]*\)|[^\s()]+', label.split(',')[0]):
        acronym = token[1:-1]
        if not token.startswith('('):
            words.append(token)
        elif acronym.isalpha() and acronym.isupper():
            # The fewest words before it whose initials (counting each part
            # of a hyphenated word) start with it: "Loan-to-Value Ratio".
            for count in range(1, len(words) + 1):
                initials = ''.join(
                    part[0] for word in words[-count:]
                    for part in re.split(r'[-–]', word) if part)
                if initials.lower().startswith(acronym.lower()):
                    words[-count:] = [acronym]
                    break
    text = re.sub(r"['’]", '', ' '.join(words)).lower()
    name = re.sub(r'[^a-z0-9]+', '_', text).strip('_')
    number = re.match(r'(\d+)_(.+)', name)
    return f'{number[2]}_{number[1]}' if number else name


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


def _after_label(line, start=None):
    """Return the column after the gap that ends a line's label, which
    starts at `start` (by default, the line's first text), or None.

    """
    if start is None:
        start = len(line) - len(line.lstrip())
    gap = re.search(r'\s{2,}(?=\S)', line[start:])
    return start + gap.end() if gap else None


def parse(text):
    """Return {table: [_Field, ...]} from the dictionary's text."""
    tables = {}
    pending = []
    field = None
    values_col = desc_col = None
    # Whether rows give header names (2024 and later).
    named = True
    # The table a dictionary before 2024 describes, from its page titles.
    properties = title = None
    # Whether lines are page titles, between a page number and the headings.
    titles = False
    # Label lines after a gap, which belong to the next row if it follows.
    held = []
    for line in text.splitlines():
        if HEADINGS.match(line):
            values_col = line.index('Values')
            desc_col = line.index('Description')
            named = 'Header Name' in line
            titles = False
            continue
        if not named and PAGE.match(line):
            titles = True
        if titles:
            titles = not TITLES_END.match(line)
            if field is not None:
                field.label_open = False
            continue
        if title is None and (match := TITLE_PROPERTIES.match(line)):
            properties = match['properties'].lower()
            continue
        if title is None and properties and (match := TITLE_FILE.match(line)):
            prefix = 'SF' if properties == 'single-family' else 'MF'
            if match['ctf']:
                title = f'{prefix} CTF'
            elif match['letter']:
                title = f'{prefix} NF{match["letter"].upper()}'
            else:
                title = f'{prefix} NF{match["level"][0].upper()}'
            continue
        footer = FOOTER.match(line)
        if footer:
            tables.setdefault(footer['table'], []).extend(pending)
            pending, field = [], None
            continue
        match = (FIELD if named else UNNAMED_FIELD).match(line)
        if match and values_col is not None:
            number = int(match['number'])
            row_values = values_col
            if not named:
                # The label ends at a gap: the values (or, with none, the
                # description) start after it, where a centered "Values"
                # heading may not.
                ends = [_after_label(line, match.start('rest'))] + [
                    _after_label(previous) for previous in held]
                row_values = min([values_col] + [e for e in ends if e])
            field = _Field(
                number, int(match['last'] or number), int(match['width']),
                match.groupdict().get('name'), row_values, desc_col)
            for previous in held:
                field.add_line(previous)
            held = []
            field.add_line(line, match.start('rest'))
            pending.append(field)
        elif field is not None and line.strip():
            if not named and field.after_gap and field.label_text(line):
                held.append(line)
                continue
            for previous in held:
                field.add_line(previous)
            held = []
            field.add_line(line)
        elif field is not None and not named:
            for previous in held:
                field.add_line(previous)
            held = []
            field.label_open = False
    if not named and title and pending:
        tables.setdefault(title, []).extend(pending)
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
    """Check a table's fields are numbered 1, 2, ... in order, which they
    wouldn't be if a field was missed or misread, and have different names.

    Fields out of order, or repeated names, are errors. Gaps in the numbers
    are warnings: dictionaries before 2024 number the multifamily unit
    class fields 1, 2, 11, 12, ..., which the data bears out.

    """
    numbers = [row['number'] for row in rows]
    if numbers[:1] != [1] or numbers != sorted(set(numbers)):
        sys.exit(f'{table}: fields are numbered {numbers}, not 1 to '
                 f'{len(numbers)}; the dictionary may not have parsed')
    gaps = [(a, b) for a, b in itertools.pairwise(numbers) if b != a + 1]
    if gaps:
        skipped = ', '.join(f'{a + 1}-{b - 1}' if b - a > 2 else f'{a + 1}'
                            for a, b in gaps)
        print(f'warning: {table}: no field numbered {skipped}; check the '
              f'spec against the data', file=sys.stderr)
    names = [row['name'] for row in rows]
    repeated = sorted({name for name in names if names.count(name) > 1})
    if repeated:
        sys.exit(f'{table}: fields have the same names: '
                 f'{", ".join(repeated)}; edit the dictionary text to tell '
                 f'them apart')


def main():
    parser = argparse.ArgumentParser(
        description=__doc__.split('\n\n')[0],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('dictionary', nargs='+', help='the data dictionary '
                        '(PDF, or text from pdftotext -layout); before 2024, '
                        'one per table')
    parser.add_argument('outdir', type=Path, help='directory for the specs')
    args = parser.parse_args()
    tables = {}
    for dictionary in args.dictionary:
        for table, fields in parse(dictionary_text(dictionary)).items():
            if table in tables:
                sys.exit(f'{dictionary}: {table} is in another dictionary too')
            tables[table] = fields
    if not tables:
        sys.exit('no tables found; are these PUDB data dictionaries?')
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
