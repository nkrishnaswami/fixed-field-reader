# fixedfieldreader

[![CI](https://github.com/nkrishnaswami/fixed-field-reader/actions/workflows/ci.yml/badge.svg)](https://github.com/nkrishnaswami/fixed-field-reader/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/fixedfieldreader)](https://pypi.org/project/fixedfieldreader/)
[![Docs](https://img.shields.io/badge/docs-API-blue)](https://nkrishnaswami.github.io/fixed-field-reader/)

An analog of `csv.reader` and `csv.DictReader` for files with fixed-width
fields, where each field has a set width and is padded with spaces. Several
US government websites publish datasets this way, for example:
 * [FHFA Public Use Databases](https://www.fhfa.gov/data/pudb)
 * [NCHS mortality public use data](https://www.cdc.gov/nchs/nvss/mortality_public_use_data.htm)

## Installation
```bash
pip install fixedfieldreader
```
It requires Python 3.11 or newer, and has no dependencies.

## Usage
Describe each field as a `(name, width, type)` tuple, then make readers for
files opened in binary mode (or any iterable of `bytes` lines):

```python
import fixedfieldreader as ffr

factory = ffr.FixedFieldReaderFactory(
    ('reserved', 2, 'x'),
    ('name', 5, 's'),
    ('count', 3, 'int', '999'),
    ('price', 7, 'decimal:2'),
    ('sold', 8, 'date:%Y%m%d'),
)
with open('data.txt', 'rb') as file:
    for row in factory.reader(file):
        print(row.name, row.count, row.price, row.sold)
```

A field's `type` is one of:

| Type | Value |
| --- | --- |
| `'x'` | skipped (its name isn't used, so it can repeat) |
| `'s'` or `'str'` | a string, with the padding stripped |
| `'int'`, `'float'` or `'decimal'` | an `int`, `float` or `decimal.Decimal` |
| `'decimal:N'` | a `Decimal` with N implied decimal places: `'decimal:2'` reads `0012345` as `123.45` |
| `'date:FORMAT'`, `'datetime:FORMAT'` | a `datetime.date` or `datetime` parsed with [`strptime`](https://docs.python.org/3/library/datetime.html#format-codes) |
| a callable | whatever it returns, given the field's stripped text (e.g. `str.split`) |

A blank field is `None`, unless it's a string, which is `''`. An optional
fourth element gives values (a string or a list of strings) that also mean
missing and are read as `None`, such as `'999'` above or `'9'` for "not
available".
- **Rows:** by default each row is a namedtuple. With `usedict=True` it's a dict instead.
- **Field names:** names that aren't valid identifiers, or that repeat, get positional names in the namedtuple (e.g. `_0`).
- **Line length:** with `wholeline=True`, a line whose length isn't exactly the total width of the fields is an error. By default, longer lines are allowed and the extra bytes ignored.
- **Malformed lines:** a line of the wrong length raises a `RowLengthError`, and a field that can't be decoded or converted raises a `RowValueError` (with its `field` and `value`). `badlines` says what to do with such lines: `'error'` (the default) raises, `'warn'` logs a warning and skips the line, and `'ignore'` skips it silently.
- **Encoding:** fields are decoded as UTF-8; pass e.g. `encoding='latin-1'` to `reader` for other files.

### Specs
Record layouts usually give fields' positions rather than widths. Give
`from_positions` each field's first and last positions (counted from 1,
inclusive), and the bytes between fields are skipped:

```python
factory = ffr.FixedFieldReaderFactory.from_positions(
    ('resident_status', 20, 20, 's'),
    ('sex', 69, 69, 's'),
    ('data_year', 102, 105, 'int'),
)
```

For files whose fields are separated by spaces, pass `separator=1`.

A spec can also be a CSV file, with a header row naming its columns: `name`;
`width`, or `start` and `end`; and optionally `type` (blank means `'s'`) and
`na_values` (separated by `|`). Other columns are ignored, so the spec can
document its fields too:

```python
factory = ffr.FixedFieldReaderFactory.from_csv(
    'spec.csv', separator=1, types={'conditions': str.split})
```

`types` overrides fields' types, for callables, which a CSV file can't hold.

[`examples/pudb_spec.py`](https://github.com/nkrishnaswami/fixed-field-reader/blob/main/examples/pudb_spec.py)
makes CSV specs from the data dictionaries of FHFA's
[Enterprise Public Use Database](https://www.fhfa.gov/data/pudb),
including each field's missing-value codes and whether it's a decimal or an
integer amount. It reads the single dictionary of 2024 and later releases,
and the per-table dictionaries of earlier ones (checked on 2018 and 2023),
naming their fields from their labels. The specs for the 2024 and 2023
releases are in
[`examples/pudb`](https://github.com/nkrishnaswami/fixed-field-reader/tree/main/examples/pudb):

```python
factory = ffr.FixedFieldReaderFactory.from_csv(
    'examples/pudb/2024/sf_ctf.csv', separator=1)
with open('fnma_sf2024c_loans.txt', 'rb') as file:
    for row in factory.reader(file, wholeline=True):
        ...
```

Similarly,
[`examples/cdc_mortality_spec.py`](https://github.com/nkrishnaswami/fixed-field-reader/blob/main/examples/cdc_mortality_spec.py)
makes a CSV spec, with positions, from an NCHS
[mortality multiple cause-of-death](https://www.cdc.gov/nchs/nvss/mortality_public_use_data.htm)
record layout PDF. The specs for 2016 and 2020 are in
[`examples/cdc`](https://github.com/nkrishnaswami/fixed-field-reader/tree/main/examples/cdc):

```python
factory = ffr.FixedFieldReaderFactory.from_csv('examples/cdc/mort2020.csv')
```

The [API documentation](https://nkrishnaswami.github.io/fixed-field-reader/)
describes every class and method. For worked examples on CDC mortality and FHFA PUDB data, covering positions,
CSV specs, separators, every type, missing values, errors and encodings, see
[examples.ipynb](https://github.com/nkrishnaswami/fixed-field-reader/blob/main/examples/examples.ipynb).

## Development
```bash
uv sync                    # install, with the dev tools
uv run pytest --cov        # tests, with line and branch coverage
uv run ruff check .
uv build
```
CI requires 100% line and branch coverage. To run the example notebook, add
its dependencies with `uv sync --group examples`.

Publishing a GitHub release, tagged `v` plus the version in `pyproject.toml`,
uploads it to PyPI.

## TODO
* Add support for optional fields and mixed line formats.

## License
Licensed under the
[Apache License, Version 2.0](https://github.com/nkrishnaswami/fixed-field-reader/blob/main/LICENSE.txt).
