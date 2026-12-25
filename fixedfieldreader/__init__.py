"""Read files whose lines are fixed-width fields.

Describe the fields with `FixedFieldReaderFactory`, by their widths (or
with `FixedFieldReaderFactory.from_positions` or
`FixedFieldReaderFactory.from_csv`), then iterate over a reader for a file
opened in binary mode. Each line is a namedtuple (or, with `usedict=True`,
a dict) of its fields, stripped of padding and converted to their types,
with missing values as `None`:

```python
import fixedfieldreader as ffr

factory = ffr.FixedFieldReaderFactory(
    ('state', 2, 's'),
    ('county', 3, 's'),
    ('population', 9, 'int'),
    ('median_age', 4, 'decimal:1', '9999'),
)
with open('counties.txt', 'rb') as file:
    for row in factory.reader(file, wholeline=True):
        print(row.state, row.county, row.population, row.median_age)
```

Lines that are the wrong length, or fields that can't be converted, raise a
`RowError`, or are logged and skipped, as the reader's `badlines` says.

The [repository](https://github.com/nkrishnaswami/fixed-field-reader) has an
[example notebook](https://github.com/nkrishnaswami/fixed-field-reader/blob/main/examples/examples.ipynb)
and scripts that make specs from CDC mortality and FHFA PUDB record layouts.
"""
from .error import Error, InitError, RowError, RowLengthError, RowValueError
from .fixedfieldreader import (
    FixedFieldDictReader,
    FixedFieldReader,
    FixedFieldReaderFactory,
)

__all__ = [
    'Error',
    'FixedFieldDictReader',
    'FixedFieldReader',
    'FixedFieldReaderFactory',
    'InitError',
    'RowError',
    'RowLengthError',
    'RowValueError',
]
