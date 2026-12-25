# fixedfieldreader

[![CI](https://github.com/nkrishnaswami/fixed-field-reader/actions/workflows/ci.yml/badge.svg)](https://github.com/nkrishnaswami/fixed-field-reader/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/fixedfieldreader)](https://pypi.org/project/fixedfieldreader/)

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
Describe each field as a `(name, width, type)` tuple, where `type` is a
[`struct`](https://docs.python.org/3/library/struct.html) format character:
`s` for a field to read, or `x` for one to skip. Then make readers for files
opened in binary mode (or any iterable of `bytes` lines):

```python
import fixedfieldreader as ffr

factory = ffr.FixedFieldReaderFactory(
    ('reserved', 2, 'x'),
    ('name', 5, 's'),
    ('count', 3, 's'),
)
with open('data.txt', 'rb') as file:
    for row in factory.reader(file):
        print(row.name, row.count)
```

Fields come back as strings with the padding stripped.
- **Rows:** by default each row is a namedtuple. With `usedict=True` it's a dict instead.
- **Field names:** names that aren't valid identifiers, or that repeat, get positional names in the namedtuple (e.g. `_0`).
- **Line length:** with `wholeline=True`, a line whose length isn't exactly the total width of the fields is an error. By default, longer lines are allowed and the extra bytes ignored.
- **Malformed lines:** `badlines` says what to do with them: `'error'` (the default) raises a `RowLengthError`, `'warn'` logs a warning and skips the line, and `'ignore'` skips it silently.

For a worked example on CDC mortality data, see
[examples.ipynb](https://github.com/nkrishnaswami/fixed-field-reader/blob/master/examples/examples.ipynb).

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
[Apache License, Version 2.0](https://github.com/nkrishnaswami/fixed-field-reader/blob/master/LICENSE.txt).
