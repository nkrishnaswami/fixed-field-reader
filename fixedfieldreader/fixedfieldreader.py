# Copyright 2019 Natarajan Krishnaswami
# 
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# 
#     http://www.apache.org/licenses/LICENSE-2.0
# 
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.


"""Readers for lines of fixed-width fields, and the factory that makes them.

`FixedFieldReaderFactory` describes the fields, from widths, positions or
a CSV spec, and makes readers for files with `FixedFieldReaderFactory.reader`.
"""
import csv
import logging
import os
import struct
from collections import namedtuple
from datetime import datetime
from decimal import Decimal, InvalidOperation

from .error import Error, InitError, RowLengthError, RowValueError

logger = logging.getLogger(__name__)


# Field types named by a string, and their converters. None means the field
# is kept as a string (and a blank one stays '' rather than None).
_SIMPLE_TYPES = {
    's': None,
    'str': None,
    'int': int,
    'float': float,
    'decimal': Decimal,
}


def _implied_decimal(places):
    """Return a converter to a `Decimal` with `places` implied decimals."""
    def convert(text):
        return Decimal(text).scaleb(-places)
    return convert


def _date(fmt):
    """Return a converter to a `datetime.date`, parsed with `fmt`."""
    def convert(text):
        return datetime.strptime(text, fmt).date()
    return convert


def _datetime(fmt):
    """Return a converter to a `datetime.datetime`, parsed with `fmt`."""
    def convert(text):
        return datetime.strptime(text, fmt)
    return convert


def _converter(name, type):
    """Return the converter for a field's type.

    That's None for a string, else a callable taking the field's stripped
    text.
    """
    if type is str:
        return None
    if callable(type):
        return type
    if isinstance(type, str):
        kind, sep, arg = type.partition(':')
        if not sep and kind in _SIMPLE_TYPES:
            return _SIMPLE_TYPES[kind]
        if sep and kind == 'decimal' and arg.isdigit():
            return _implied_decimal(int(arg))
        if sep and arg and kind == 'date':
            return _date(arg)
        if sep and arg and kind == 'datetime':
            return _datetime(arg)
    raise InitError(
        f'field "{name}" has type {type!r}; the type must be "x", "s", "str", '
        '"int", "float", "decimal", "decimal:N" (N implied decimal places), '
        '"date:FORMAT", "datetime:FORMAT" (strptime formats), or a callable')


class _Field:
    """A field that's read: its name, converter and missing values."""
    def __init__(self, name, convert, na_values):
        self.name = name
        self.convert = convert
        self.na_values = na_values


class FixedFieldReaderBase:
    """Base class of the readers, which read lines of fixed-width fields.

    Readers are usually made by `FixedFieldReaderFactory.reader`, which
    supplies `struct`, `names` and `fields`.

    Args:
        file: The lines to read, as `bytes`: a file opened in binary mode,
            or any iterable of `bytes`. Line endings are ignored.
        struct: A `struct.Struct` that splits a line into its fields: an
            `s` format for each field, and `x` for bytes to skip.
        names: The fields' names, in order.
        wholeline: If true, a line must be exactly as long as the fields;
            otherwise bytes after the last field are ignored.
        badlines: What to do with a line that's the wrong length
            (`RowLengthError`) or has a field that can't be decoded or
            converted (`RowValueError`): `'error'` raises the error,
            `'warn'` logs it as a warning and skips the line, and
            `'ignore'` skips the line.
        fields: How to convert each field, from `FixedFieldReaderFactory`.
            By default every field is a string.
        encoding: The encoding of the fields' bytes.

    Raises:
        InitError: If `badlines` isn't one of those values.
    """
    def __init__(self, file, struct, names, wholeline, badlines, *,
                 fields=None, encoding='utf-8'):
        self.file = file
        self.struct = struct
        self.names = list(names)
        if fields is None:
            fields = [_Field(name, None, frozenset()) for name in self.names]
        self.fields = fields
        self.encoding = encoding
        if badlines not in {'error', 'warn', 'ignore'}:
            raise InitError(
                f'`badlines` must be one of "error", "warn" or "ignore", not "{badlines}"')
        self.badlines = badlines
        if wholeline:
            self.unpack = self.struct.unpack
        else:
            self.unpack = self.struct.unpack_from
        self.line_num = None

    def _readlines(self):
        for line_num, line in enumerate(self.file, 1):
            self.line_num = line_num
            yield line
        
    def _split(self, line):
        line = line.rstrip(b'\r\n')
        try:
            raw = self.unpack(line)
        except struct.error as error:
            raise RowLengthError(
                self.line_num,
                str(error) + f" but line is {len(line)} bytes",
                exp_len=self.struct.size,
                act_len=len(line)) from error
        return tuple(
            self._convert(field, value)
            for field, value in zip(self.fields, raw, strict=True)
        )

    def _convert(self, field, value):
        try:
            text = value.decode(self.encoding).strip()
        except UnicodeDecodeError as error:
            raise RowValueError(
                self.line_num, field.name, value,
                f'can\'t decode it as {self.encoding}: {error}') from error
        if text in field.na_values:
            return None
        if field.convert is None:
            return text
        if not text:
            return None
        try:
            return field.convert(text)
        except (ValueError, TypeError, ArithmeticError) as error:
            # decimal's own message is a list of signal classes.
            reason = ('not a valid decimal number'
                      if isinstance(error, InvalidOperation) else error)
            raise RowValueError(
                self.line_num, field.name, text,
                f'can\'t convert it: {reason}') from error


class FixedFieldReader(FixedFieldReaderBase):
    """Reads lines of fixed-width fields, giving each line as a namedtuple.

    Iterating over the reader gives a `Row` namedtuple for each line, whose
    attributes are the fields' names. Names that aren't valid identifiers
    (e.g. `358_cause_recode`) or are repeated get positional names instead
    (e.g. `_39`), as with `collections.namedtuple`'s `rename`.

    Readers are usually made by `FixedFieldReaderFactory.reader`.

    Args:
        file: The lines to read, as `bytes`: a file opened in binary mode,
            or any iterable of `bytes`. Line endings are ignored.
        struct: A `struct.Struct` that splits a line into its fields: an
            `s` format for each field, and `x` for bytes to skip.
        names: The fields' names, in order.
        wholeline: If true, a line must be exactly as long as the fields;
            otherwise bytes after the last field are ignored.
        badlines: What to do with a line that's the wrong length
            (`RowLengthError`) or has a field that can't be decoded or
            converted (`RowValueError`): `'error'` raises the error,
            `'warn'` logs it as a warning and skips the line, and
            `'ignore'` skips the line.
        **kwargs: `fields`, how to convert each field (from the factory;
            by default every field is a string), and `encoding`, the
            encoding of the fields' bytes (by default UTF-8).

    Raises:
        InitError: If `badlines` isn't one of those values.

    Attributes:
        Row: The namedtuple class of the rows.

    Example:
        ```python
        factory = FixedFieldReaderFactory(('name', 6, 's'), ('age', 3, 'int'))
        for row in factory.reader([b'Ada    36', b'Alan   41']):
            print(row.name, row.age)
        ```
    """
    def __init__(self, file, struct, names, wholeline, badlines='error',
                 **kwargs):
        super().__init__(file, struct, names, wholeline, badlines, **kwargs)
        self.Row = namedtuple('Row', self.names, rename=True)

    def __iter__(self):
        """Yield a `Row` namedtuple of each line's fields.

        Raises:
            RowError: For a line that can't be read, if `badlines` is
                `'error'`.
        """
        for line in self._readlines():
            try:
                yield self.Row._make(self._split(line))
            except Error as e:
                if self.badlines == 'error':
                    raise
                elif self.badlines == 'warn':
                    logger.warning(str(e))
                else:
                    pass


class FixedFieldDictReader(FixedFieldReaderBase):
    """Reads lines of fixed-width fields, giving each line as a dict.

    Iterating over the reader gives a dict for each line, mapping the
    fields' names to their values. Use it for names that aren't valid
    identifiers; `FixedFieldReader`'s namedtuples are otherwise lighter.

    Readers are usually made by `FixedFieldReaderFactory.reader`.

    Args:
        file: The lines to read, as `bytes`: a file opened in binary mode,
            or any iterable of `bytes`. Line endings are ignored.
        struct: A `struct.Struct` that splits a line into its fields: an
            `s` format for each field, and `x` for bytes to skip.
        names: The fields' names, in order.
        wholeline: If true, a line must be exactly as long as the fields;
            otherwise bytes after the last field are ignored.
        badlines: What to do with a line that's the wrong length
            (`RowLengthError`) or has a field that can't be decoded or
            converted (`RowValueError`): `'error'` raises the error,
            `'warn'` logs it as a warning and skips the line, and
            `'ignore'` skips the line.
        **kwargs: `fields`, how to convert each field (from the factory;
            by default every field is a string), and `encoding`, the
            encoding of the fields' bytes (by default UTF-8).

    Raises:
        InitError: If `badlines` isn't one of those values.
    """
    def __init__(self, file, struct, names, wholeline, badlines='error',
                 **kwargs):
        super().__init__(file, struct, names, wholeline, badlines, **kwargs)

    def __iter__(self):
        """Yield a dict of each line's fields.

        Raises:
            RowError: For a line that can't be read, if `badlines` is
                `'error'`.
        """
        for line in self._readlines():
            try:
                yield dict(zip(self.names, self._split(line), strict=True))
            except Error as e:
                if self.badlines == 'error':
                    raise
                elif self.badlines == 'warn':
                    logger.warning(str(e))
                else:
                    pass


class FixedFieldReaderFactory:
    """Describes lines' fixed-width fields, and makes readers for them.

    Each field is described by a tuple of `(name, len, type)` or
    `(name, len, type, na_values)`:

    - `name` is the field's name.
    - `len` is its width in bytes.
    - `type` says how to read it:
        - `'x'`: skip it (its name isn't used, so it can repeat);
        - `'s'` or `'str'`: a string, with the padding stripped;
        - `'int'`, `'float'` or `'decimal'` (`decimal.Decimal`);
        - `'decimal:N'`: a `Decimal` whose digits have N implied decimal
          places, e.g. `'decimal:2'` reads `12345` as 123.45;
        - `'date:FORMAT'` or `'datetime:FORMAT'`: a `datetime.date` or
          `datetime.datetime`, parsed by `strptime` with FORMAT, e.g.
          `'date:%Y%m%d'`;
        - a callable, called with the field's stripped text.

      A blank field is `None`, unless it's a string, which is `''`.
    - `na_values` (a string, or an iterable of strings) are values that
      also mean missing, and are read as `None`, e.g. `'9'` for "not
      available".

    To describe fields by their positions instead, as record layouts
    usually give them, use `from_positions`; to read them from a CSV
    file, use `from_csv`.

    Args:
        *descriptors: The fields, in order, as tuples like those above.
        separator: The number of bytes between fields (e.g. 1 if they're
            separated by a space), which are skipped.

    Attributes:
        descriptors: The fields' `Descriptor`s, including skipped ones.
        names: The names of the fields that are read (not skipped).
        fields: How each of those fields is converted, for the readers.
        struct: The `struct.Struct` that splits lines into fields.
        fmtstring: Its format string.
        separator: The number of bytes between fields.

    Raises:
        InitError: If a width isn't a positive integer, a type is unknown,
            or `separator` isn't a non-negative integer.

    Example:
        ```python
        import fixedfieldreader as ffr

        factory = ffr.FixedFieldReaderFactory(
            ('state', 2, 's'),
            ('filler', 3, 'x'),
            ('population', 9, 'int'),
            ('rate', 6, 'decimal:3', '999999'),
        )
        with open('data.txt', 'rb') as file:
            for row in factory.reader(file):
                print(row.state, row.population, row.rate)
        ```
    """
    Descriptor = namedtuple(
        'Descriptor', ['name', 'len', 'type', 'na_values'], defaults=[()])
    Descriptor.__doc__ = """A field's description.

    It's a namedtuple of `(name, len, type, na_values)`, with `na_values`
    optional (by default, none)."""

    def __init__(self, *descriptors, separator=0):
        if (not isinstance(separator, int) or isinstance(separator, bool)
                or separator < 0):
            raise InitError(
                f'`separator` is {separator!r}; it must be a non-negative '
                'integer')
        self.separator = separator
        self.descriptors = [
            self.Descriptor(*descriptor) for descriptor in descriptors
        ]
        fields = []
        formats = []
        for descriptor in self.descriptors:
            if (not isinstance(descriptor.len, int)
                    or isinstance(descriptor.len, bool)
                    or descriptor.len < 1):
                raise InitError(
                    f'field "{descriptor.name}" has width {descriptor.len!r}; '
                    'it must be a positive integer')
            if descriptor.type == 'x':
                formats.append(f'{descriptor.len}x')
                continue
            na_values = descriptor.na_values
            if isinstance(na_values, str):
                na_values = [na_values]
            fields.append(_Field(
                descriptor.name,
                _converter(descriptor.name, descriptor.type),
                frozenset(na_values)))
            formats.append(f'{descriptor.len}s')
        joiner = f' {separator}x ' if separator else ' '
        self.fmtstring = joiner.join(formats)
        self.struct = struct.Struct(self.fmtstring)
        self.fields = fields
        self.names = [field.name for field in fields]

    @classmethod
    def from_positions(cls, *fields):
        """Make a factory from fields' positions rather than their widths.

        Record layouts usually give fields' first and last positions.

        Args:
            *fields: Tuples of `(name, start, end, type)` or
                `(name, start, end, type, na_values)`, in order. `start`
                and `end` are the field's first and last positions, counted
                from 1 and inclusive, so a field in positions 5-7 is 3 bytes
                wide.
                `name`, `type` and `na_values` are as for the constructor.
                The bytes between fields are skipped.

        Returns:
            A `FixedFieldReaderFactory`.

        Raises:
            InitError: If a field's positions aren't positive integers, it
                ends before it starts, or it starts before the previous
                field ends.

        Example:
            ```python
            factory = FixedFieldReaderFactory.from_positions(
                ('resident_status', 20, 20, 's'),
                ('education', 63, 63, 'int', '9'),
                ('icd10', 146, 149, 's'),
            )
            ```
        """
        descriptors = []
        next_start = 1
        for name, start, end, *rest in fields:
            for value in (start, end):
                if (not isinstance(value, int) or isinstance(value, bool)
                        or value < 1):
                    raise InitError(
                        f'field "{name}" has positions {start!r}-{end!r}; '
                        'they must be positive integers')
            if end < start:
                raise InitError(
                    f'field "{name}" ends (at {end}) before it starts '
                    f'(at {start})')
            if start < next_start:
                raise InitError(
                    f'field "{name}" starts at {start}, before the previous '
                    f'field ends (at {next_start - 1})')
            if start > next_start:
                descriptors.append(('', start - next_start, 'x'))
            descriptors.append((name, end - start + 1, *rest))
            next_start = end + 1
        return cls(*descriptors)

    @classmethod
    def from_csv(cls, file, *, separator=0, types=None):
        """Make a factory from a spec in a CSV file.

        The CSV file has a header row naming its columns:

        - `name`: the field's name (required);
        - `width`, or `start` and `end`: the field's width, or its first
          and last positions (counted from 1, inclusive), as in
          `from_positions`;
        - `type`: the field's type, as for the constructor (optional;
          blank means `'s'`);
        - `na_values`: values that mean missing, separated by `|`
          (optional).

        Other columns (e.g. descriptions) are ignored.

        Args:
            file: A path, or a text file opened with `newline=''`.
            separator: The number of bytes between fields, as for the
                constructor (only with `width`).
            types: A dict mapping field names to types that override the
                spec's, e.g. callables, which a CSV file can't hold.

        Returns:
            A `FixedFieldReaderFactory`.

        Raises:
            InitError: If the spec is malformed, or `types` names a field
                that isn't in it.

        Example:
            ```python
            factory = FixedFieldReaderFactory.from_csv(
                'examples/pudb/2024/sf_ctf.csv', separator=1,
                types={'rate_orig': float})
            ```
        """
        if isinstance(file, (str, os.PathLike)):
            with open(file, newline='', encoding='utf-8') as f:
                return cls.from_csv(f, separator=separator, types=types)
        types = dict(types or {})
        reader = csv.DictReader(file)
        columns = set(reader.fieldnames or ())
        if 'name' not in columns:
            raise InitError('the spec has no "name" column')
        by_position = {'start', 'end'} <= columns
        if not by_position and 'width' not in columns:
            raise InitError(
                'the spec needs a "width" column, or "start" and "end" '
                'columns')
        if by_position and separator:
            raise InitError('`separator` only applies to specs with widths')
        rows = []
        for line_num, row in enumerate(reader, 2):
            name = row['name']
            type = types.pop(name, None) or (row.get('type') or '').strip() or 's'
            na_values = [
                value.strip()
                for value in (row.get('na_values') or '').split('|')
                if value.strip()
            ]
            try:
                if by_position:
                    position = (int(row['start']), int(row['end']))
                else:
                    position = (int(row['width']),)
            except (TypeError, ValueError) as error:
                raise InitError(
                    f'line {line_num} of the spec (field "{name}"): {error}'
                ) from error
            rows.append((name, *position, type, na_values))
        if types:
            raise InitError(
                '`types` names fields that are not in the spec: '
                + ', '.join(sorted(types)))
        if by_position:
            return cls.from_positions(*rows)
        return cls(*rows, separator=separator)

    def reader(self, file, *, wholeline=False, usedict=False, badlines='error',
               encoding='utf-8'):
        """Make a reader for a file's lines.

        Args:
            file: The lines to read, as `bytes`: a file opened in binary
                mode, or any iterable of `bytes`.
            wholeline: If true, a line must be exactly as long as the
                fields; otherwise bytes after the last field are ignored.
            usedict: If true, make a `FixedFieldDictReader`, which gives
                dicts, instead of a `FixedFieldReader`, which gives
                namedtuples.
            badlines: What to do with a line that's the wrong length
                (`RowLengthError`) or has a field that can't be decoded or
                converted (`RowValueError`): `'error'` raises the error,
                `'warn'` logs it as a warning and skips the line, and
                `'ignore'` skips the line.
            encoding: The encoding of the fields' bytes, e.g. `'latin-1'`.

        Returns:
            A `FixedFieldReader` or `FixedFieldDictReader`, to iterate over.

        Raises:
            InitError: If `badlines` isn't one of those values.
        """
        cls = FixedFieldDictReader if usedict else FixedFieldReader
        return cls(file, self.struct, self.names, wholeline, badlines,
                   fields=self.fields, encoding=encoding)
