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
import logging
import struct
from collections import namedtuple
from datetime import datetime
from decimal import Decimal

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
            raise RowValueError(
                self.line_num, field.name, text,
                f'can\'t convert it: {error}') from error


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

    def __init__(self, *descriptors):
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

        """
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
        self.fmtstring = ' '.join(formats)
        self.struct = struct.Struct(self.fmtstring)
        self.fields = fields
        self.names = [field.name for field in fields]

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
