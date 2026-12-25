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

from .error import Error, InitError, RowLengthError

logger = logging.getLogger(__name__)


class FixedFieldReaderBase:
    """Base class for reading iterables of lines structured as fixed-width
    fields.

    """
    def __init__(self, file, struct, names, wholeline, badlines):
        """@param file the file (iterable of lines) to read.
        @param struct the struct instance for the fields.
        @param names an iterable of field names.
        @param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records.

        """
        self.file = file
        self.struct = struct
        self.names = names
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
            return tuple(
                x.strip().decode('utf-8')
                for x in self.unpack(line)
            )
        except struct.error as error:
            raise RowLengthError(
                self.line_num,
                str(error) + f" but line is {len(line)} bytes",
                exp_len=self.struct.size,
                act_len=len(line)) from error


class FixedFieldReader(FixedFieldReaderBase):
    """Class for reading files with lines structured as fixed-width fields
    and providing fields as namedtuples.

    """
    def __init__(self, file, struct, names, wholeline, badlines='error'):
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

        """
        super().__init__(file, struct, names, wholeline, badlines)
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
    def __init__(self, file, struct, names, wholeline, badlines='error'):
        """@param file the file (iterable of lines) to read.
        @param struct the struct instance for the fields.
        @param names an iterable of field names.
        @param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records.

        """
        super().__init__(file, struct, names, wholeline, badlines)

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
    Descriptor = namedtuple('Descriptor', ['name', 'len', 'type'])

    def __init__(self, *descriptors):
        """@param *descriptors tuples of (`name`, `len`, `type`)
             tuples. `name` is the name of the field in the dictionary.
             `len` is the length in bytes. `type` is the type code from
             the `struct` package.

        """
        self.descriptors = [
            self.Descriptor(*descriptor) for descriptor in descriptors
        ]
        self.fmtstring = ' '.join(
            str(descriptor.len) + descriptor.type
            for descriptor in self.descriptors
        )
        self.struct = struct.Struct(self.fmtstring)
        self.names = [
            descriptor.name for descriptor in self.descriptors
            if descriptor.type != 'x'
        ]

    def reader(self, file, *, wholeline=False, usedict=False, badlines='error'):
        """@param wholeline if true, throw an exception if the field
          sizes do not comprise the entire line.
        @param usedict create a `FixedFieldDictReader` instead of a `FixedFieldReader`
        @param badlines one of 'error' (raise an exception), 'warn'
          (print a warning and continue), and 'ignore' (silently
          continue) to control behavior on processing malformed
          records.
        """
        if usedict:
            return FixedFieldDictReader(file, self.struct, self.names, wholeline, badlines)
        else:
            return FixedFieldReader(file, self.struct, self.names, wholeline, badlines)
