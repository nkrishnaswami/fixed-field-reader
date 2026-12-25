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


"""This contains classes for reading files with lines structured as
fixed-width fields and a factory for creating them.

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
    def convert(text):
        return Decimal(text).scaleb(-places)
    return convert


def _date(fmt):
    def convert(text):
        return datetime.strptime(text, fmt).date()
    return convert


def _datetime(fmt):
    def convert(text):
        return datetime.strptime(text, fmt)
    return convert


def _converter(name, type):
    """Return the converter for a field's type: None for a string, else a
    callable taking the field's stripped text.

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
    """Base class for reading iterables of lines structured as fixed-width
    fields.

    """
    def __init__(self, file, struct, names, wholeline, badlines, *,
                 fields=None, encoding='utf-8'):
        """@param file the file (iterable of lines) to read.
        @param struct the struct instance for the fields.
        @param names an iterable of field names.
        @param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records.
        @param fields how to convert each field (from
          `FixedFieldReaderFactory`); by default, all are strings.
        @param encoding the encoding of the fields' bytes.

        """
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
    """Class for reading files with lines structured as fixed-width fields
    and providing fields as namedtuples.

    """
    def __init__(self, file, struct, names, wholeline, badlines='error',
                 **kwargs):
        """@param file the file (iterable of lines) to read.
        @param struct the struct instance for the fields.
        @param names an iterable of field names. Names that aren't valid
          identifiers (e.g. "358_cause_recode") or are repeated get
          positional names in the namedtuple (e.g. "_39"); see
          `collections.namedtuple`'s `rename` argument.
        @param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records.
        @param kwargs `fields` and `encoding`; see
          `FixedFieldReaderBase`.

        """
        super().__init__(file, struct, names, wholeline, badlines, **kwargs)
        self.Row = namedtuple('Row', self.names, rename=True)

    def __iter__(self):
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
    """Class for reading files with lines structured as fixed-width fields
    and providing fields as dicts.

    """
    def __init__(self, file, struct, names, wholeline, badlines='error',
                 **kwargs):
        """@param file the file (iterable of lines) to read.
        @param struct the struct instance for the fields.
        @param names an iterable of field names.
        @param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records.
        @param kwargs `fields` and `encoding`; see
          `FixedFieldReaderBase`.

        """
        super().__init__(file, struct, names, wholeline, badlines, **kwargs)

    def __iter__(self):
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
    """Class for creating FixedFieldReaders from iterables of tuples
    describing their fields.

    """
    Descriptor = namedtuple(
        'Descriptor', ['name', 'len', 'type', 'na_values'], defaults=[()])

    def __init__(self, *descriptors, separator=0):
        """@param *descriptors tuples of (`name`, `len`, `type`) or
             (`name`, `len`, `type`, `na_values`). `name` is the name
             of the field. `len` is its width in bytes. `type` says how
             to read it:
             - "x": skip it (its name isn't used, so it can repeat);
             - "s" or "str": a string, with the padding stripped;
             - "int", "float" or "decimal" (`decimal.Decimal`);
             - "decimal:N": a `Decimal` whose digits have N implied
               decimal places, e.g. "decimal:2" reads "12345" as
               123.45;
             - "date:FORMAT" or "datetime:FORMAT": a `datetime.date`
               or `datetime.datetime`, parsed with `strptime` and
               FORMAT, e.g. "date:%Y%m%d";
             - a callable, called with the field's stripped text.
             A blank field is None, unless it's a string, which is ''.
             `na_values` (a string, or an iterable of strings) are
             values that also mean missing, and are read as None,
             e.g. "9" for "not available".
        @param separator the number of bytes between fields (e.g. 1
             if fields are separated by a space), which are skipped.

        """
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
        """Make a factory from fields' positions, as record layouts
        usually give them, rather than their widths.

        @param *fields tuples of (`name`, `start`, `end`, `type`) or
             (`name`, `start`, `end`, `type`, `na_values`), in order.
             `start` and `end` are the field's first and last
             positions, counted from 1 and inclusive, so a field in
             positions 5-7 is 3 bytes wide. The bytes between fields
             are skipped. `name`, `type` and `na_values` are as for
             the constructor.
        @return a `FixedFieldReaderFactory`.
        @raise InitError if a field's positions aren't positive
             integers, it ends before it starts, or it starts before
             the previous field ends.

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
        - `width`, or `start` and `end`: the field's width, or its
          first and last positions (counted from 1, inclusive), as in
          `from_positions`;
        - `type`: the field's type, as for the constructor (optional;
          blank means "s");
        - `na_values`: values that mean missing, separated by "|"
          (optional).
        Other columns (e.g. descriptions) are ignored.

        @param file a path, or a text file opened with `newline=''`.
        @param separator the number of bytes between fields, as for the
             constructor (only with `width`).
        @param types a dict mapping field names to types that override
             the spec's, e.g. callables, which a CSV file can't hold.
        @return a `FixedFieldReaderFactory`.
        @raise InitError if the spec is malformed.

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
        """@param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param usedict create a `FixedFieldDictReader` instead of a `FixedFieldReader`
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records: lines of the wrong length (`RowLengthError`), and
          fields that can't be decoded or converted (`RowValueError`).
        @param encoding the encoding of the file's fields, e.g.
          "latin-1".
        """
        cls = FixedFieldDictReader if usedict else FixedFieldReader
        return cls(file, self.struct, self.names, wholeline, badlines,
                   fields=self.fields, encoding=encoding)
