import logging
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO, StringIO

import pytest

import fixedfieldreader as ffr

field_descs = [
    ('f1', 2, 'x'),
    ('f2', 3, 's'),
    ('f3', 1, 's'),
]

lines = [
    b'112223\n',
    b'112223\n',
    b' 1 223\n',
    b' 1 22 \n',
    b'   22 \n',
    b'      ',
]
output_dicts = [
    {'f2': '222', 'f3': '3'},
    {'f2': '222', 'f3': '3'},
    {'f2': '22', 'f3': '3'},
    {'f2': '22', 'f3': ''},
    {'f2': '22', 'f3': ''},
    {'f2': '', 'f3': ''},
]
output_tuples = [tuple(d.values()) for d in output_dicts]

factory = ffr.FixedFieldReaderFactory(*field_descs)


def data():
    """A fresh file for each reader, so no test sees an exhausted one."""
    return BytesIO(b''.join(lines))


@pytest.mark.parametrize('wholeline', [True, False])
def test_dict_rows(wholeline):
    rows = list(factory.reader(data(), wholeline=wholeline, usedict=True))
    assert rows == output_dicts


@pytest.mark.parametrize('wholeline', [True, False])
def test_tuple_rows(wholeline):
    rows = list(factory.reader(data(), wholeline=wholeline, usedict=False))
    assert rows == output_tuples


def test_tuple_rows_are_namedtuples():
    rows = list(factory.reader(data()))
    assert all(isinstance(row, tuple) for row in rows)
    assert rows[2].f2 == '22'
    assert rows[2].f3 == '3'
    assert rows[2]._fields == ('f2', 'f3')
    assert rows[2]._asdict() == output_dicts[2]
    # A row can be read more than once.
    assert list(rows[0]) == list(rows[0]) == ['222', '3']


def test_tuple_rows_rename_invalid_and_repeated_names():
    factory = ffr.FixedFieldReaderFactory(
        ('358_cause_recode', 1, 's'), ('a', 1, 's'), ('a', 1, 's'))
    row, = factory.reader([b'123'])
    assert row == ('1', '2', '3')
    assert row._fields == ('_0', 'a', '_2')


@pytest.mark.parametrize('line', [b'1122233', b'11222'])
def test_wholeline_wrong_length_raises(line):
    with pytest.raises(ffr.RowLengthError) as info:
        list(factory.reader([line], wholeline=True, usedict=True))
    assert info.value.line_num == 1
    assert info.value.exp_len == 6
    assert info.value.act_len == len(line)


@pytest.mark.parametrize('usedict', [True, False])
def test_short_line_raises(usedict):
    line = b'11222'
    with pytest.raises(ffr.RowLengthError) as info:
        list(factory.reader([line], wholeline=False, usedict=usedict))
    assert info.value.line_num == 1
    assert info.value.exp_len == 6
    assert info.value.act_len == len(line)


def test_errors_are_exceptions():
    assert issubclass(ffr.Error, Exception)
    with pytest.raises(Exception):  # noqa: B017 (the point of the test)
        list(factory.reader([b'11222']))


def test_long_line_allowed_without_wholeline():
    rows = list(factory.reader([b'1122233'], wholeline=False, usedict=True))
    assert rows == [{'f2': '222', 'f3': '3'}]


@pytest.mark.parametrize('usedict', [True, False])
def test_warn_badlines_logs_and_continues(usedict, caplog):
    with caplog.at_level(logging.WARNING, logger='fixedfieldreader'):
        rows = list(factory.reader(
            [b'11222', b'1122233'], usedict=usedict, badlines='warn'))
    assert rows == ([{'f2': '222', 'f3': '3'}] if usedict else [('222', '3')])
    assert len(caplog.records) == 1
    assert caplog.records[0].levelno == logging.WARNING
    assert caplog.records[0].getMessage().startswith('Error at line 1: ')
    assert caplog.records[0].getMessage().endswith(' but line is 5 bytes')


@pytest.mark.parametrize('usedict', [True, False])
def test_ignore_badlines_skips_silently(usedict, caplog):
    with caplog.at_level(logging.DEBUG, logger='fixedfieldreader'):
        rows = list(factory.reader(
            [b'11222', b'1122233'], usedict=usedict, badlines='ignore'))
    assert rows == ([{'f2': '222', 'f3': '3'}] if usedict else [('222', '3')])
    assert caplog.records == []


def test_invalid_badlines_raises():
    with pytest.raises(ffr.InitError):
        factory.reader([], badlines='skip')


# ---- Field types

def test_types_convert_fields():
    factory = ffr.FixedFieldReaderFactory(
        ('s', 3, 's'),
        ('str', 3, 'str'),
        ('builtin_str', 3, str),
        ('int', 4, 'int'),
        ('float', 5, 'float'),
        ('decimal', 5, 'decimal'),
        ('cents', 6, 'decimal:2'),
        ('date', 8, 'date:%Y%m%d'),
        ('datetime', 12, 'datetime:%Y%m%d%H%M'),
        ('callable', 3, lambda text: text[::-1]),
    )
    line = b''.join([
        b' ab', b' cd', b' ef', b' -42', b'1.5e1', b' 3.25', b'-12345',
        b'20161231', b'201612312359', b'xyz'])
    row, = factory.reader([line])
    assert row == (
        'ab', 'cd', 'ef', -42, 15.0, Decimal('3.25'), Decimal('-123.45'),
        date(2016, 12, 31), datetime(2016, 12, 31, 23, 59), 'zyx')
    assert row._fields == (
        's', 'str', 'builtin_str', 'int', 'float', 'decimal', 'cents', 'date',
        'datetime', 'callable')


def test_builtin_types_as_callables():
    factory = ffr.FixedFieldReaderFactory(
        ('int', 2, int), ('float', 3, float), ('decimal', 3, Decimal))
    row, = factory.reader([b' 70.51.5'])
    assert row == (7, 0.5, Decimal('1.5'))
    assert isinstance(row.decimal, Decimal)


@pytest.mark.parametrize('usedict', [True, False])
def test_blank_fields(usedict):
    """A blank field is None, unless it's a string, which stays ''."""
    factory = ffr.FixedFieldReaderFactory(
        ('name', 3, 's'), ('count', 3, 'int'), ('when', 8, 'date:%Y%m%d'),
        ('code', 2, lambda text: 1 / 0))
    row, = factory.reader([b' ' * 16], usedict=usedict)
    expected = {'name': '', 'count': None, 'when': None, 'code': None}
    assert row == (expected if usedict else tuple(expected.values()))


def test_na_values():
    factory = ffr.FixedFieldReaderFactory(
        ('minority', 1, 'int', ['9']),
        ('income', 1, 'int', '9'),
        ('state', 2, 's', ('NA', '..')),
        ('other', 1, 'int'),
    )
    rows = list(factory.reader([b'99NA9', b'19..9', b'21OH9']))
    assert rows == [
        (None, None, None, 9), (1, None, None, 9), (2, 1, 'OH', 9)]


def test_descriptor_na_values_default():
    assert factory.descriptors[1] == ('f2', 3, 's', ())
    assert factory.descriptors[1].na_values == ()


@pytest.mark.parametrize(('desc', 'line', 'value'), [
    (('count', 3, 'int'), b'1.5', '1.5'),
    (('count', 3, 'float'), b'abc', 'abc'),
    (('count', 3, 'decimal'), b'1,5', '1,5'),
    (('count', 3, 'decimal:2'), b'x12', 'x12'),
    (('count', 6, 'date:%Y%m'), b'201613', '201613'),
    (('count', 3, lambda text: {}[text]), b'abc', None),  # KeyError: not caught
])
def test_bad_values_raise(desc, line, value):
    factory = ffr.FixedFieldReaderFactory(desc)
    if value is None:
        with pytest.raises(KeyError):
            list(factory.reader([line]))
        return
    with pytest.raises(ffr.RowValueError) as info:
        list(factory.reader([b' ' * desc[1] + b'\n', line]))
    assert isinstance(info.value, ffr.RowError)
    assert info.value.line_num == 2
    assert info.value.field == 'count'
    assert info.value.value == value
    assert isinstance(info.value.__cause__, (ValueError, ArithmeticError))
    assert str(info.value).startswith(
        f"Error at line 2: field 'count', value {value!r}: can't convert it: ")


def test_callable_errors_raise_row_value_errors():
    def convert(text):
        raise TypeError('nope')
    factory = ffr.FixedFieldReaderFactory(('f', 2, convert))
    with pytest.raises(ffr.RowValueError, match="can't convert it: nope"):
        list(factory.reader([b'ab']))


@pytest.mark.parametrize('usedict', [True, False])
def test_bad_values_follow_badlines(usedict, caplog):
    factory = ffr.FixedFieldReaderFactory(('name', 2, 's'), ('count', 2, 'int'))
    lines = [b'ab x', b'cd 7']
    with caplog.at_level(logging.WARNING, logger='fixedfieldreader'):
        rows = list(factory.reader(lines, usedict=usedict, badlines='warn'))
    assert rows == ([{'name': 'cd', 'count': 7}] if usedict else [('cd', 7)])
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith(
        "Error at line 1: field 'count', value 'x': ")
    rows = list(factory.reader(lines, usedict=usedict, badlines='ignore'))
    assert len(rows) == 1


def test_encoding():
    factory = ffr.FixedFieldReaderFactory(('name', 6, 's'))
    line = 'José  '.encode('latin-1')
    with pytest.raises(ffr.RowValueError) as info:
        list(factory.reader([line]))
    assert info.value.field == 'name'
    assert info.value.value == line
    assert "can't decode it as utf-8" in str(info.value)
    assert isinstance(info.value.__cause__, UnicodeDecodeError)
    row, = factory.reader([line], encoding='latin-1')
    assert row.name == 'José'


@pytest.mark.parametrize('type', [
    'i', 'c', 'integer', 'decimal:', 'decimal:x', 'decimal:-1', 'date:',
    'datetime:', 'int:3', 3, None,
])
def test_invalid_types_raise(type):
    with pytest.raises(ffr.InitError, match='field "f" has type'):
        ffr.FixedFieldReaderFactory(('f', 2, type))


@pytest.mark.parametrize('width', [0, -1, 1.5, '2', True])
def test_invalid_widths_raise(width):
    with pytest.raises(ffr.InitError, match='field "f" has width'):
        ffr.FixedFieldReaderFactory(('f', width, 's'))


def test_invalid_width_of_skipped_field_raises():
    with pytest.raises(ffr.InitError, match='field "gap" has width'):
        ffr.FixedFieldReaderFactory(('gap', 0, 'x'), ('f', 2, 's'))


def test_readers_made_directly_read_strings():
    """The reader classes still work without a factory: all strings."""
    import struct
    layout = struct.Struct('2x 3s 1s')
    rows = list(ffr.FixedFieldReader(data(), layout, ['f2', 'f3'], False))
    assert rows == output_tuples
    rows = list(ffr.FixedFieldDictReader(data(), layout, ['f2', 'f3'], False))
    assert rows == output_dicts


# ---- Specs: separators, positions and CSV files

def test_separator_skips_bytes_between_fields():
    factory = ffr.FixedFieldReaderFactory(
        ('a', 1, 'int'), ('b', 8, 's'), ('c', 1, 'x'), ('d', 2, 's'),
        separator=1)
    assert factory.struct.size == 1 + 8 + 1 + 2 + 3
    row, = factory.reader([b'2 20000001 3 xy'], wholeline=True)
    assert row == (2, '20000001', 'xy')


@pytest.mark.parametrize('separator', [-1, 1.0, '1', True])
def test_invalid_separator_raises(separator):
    with pytest.raises(ffr.InitError, match='`separator`'):
        ffr.FixedFieldReaderFactory(('a', 1, 's'), separator=separator)


def test_from_positions_skips_gaps():
    factory = ffr.FixedFieldReaderFactory.from_positions(
        ('status', 3, 3, 'int'),
        ('year', 5, 8, 'int', '9999'),
        ('code', 9, 10, 's'),
    )
    assert factory.struct.size == 10
    rows = list(factory.reader([b'xx1-2016AB', b'xx299999  '], wholeline=True))
    assert rows == [(1, 2016, 'AB'), (2, None, '')]
    assert rows[0]._fields == ('status', 'year', 'code')


@pytest.mark.parametrize(('fields', 'match'), [
    ([('a', 0, 1, 's')], 'positions 0-1; they must be positive integers'),
    ([('a', 1, 2.0, 's')], 'must be positive integers'),
    ([('a', True, 2, 's')], 'must be positive integers'),
    ([('a', 3, 2, 's')], 'ends \\(at 2\\) before it starts \\(at 3\\)'),
    ([('a', 1, 4, 's'), ('b', 4, 5, 's')],
     'field "b" starts at 4, before the previous field ends \\(at 4\\)'),
])
def test_from_positions_invalid_raises(fields, match):
    with pytest.raises(ffr.InitError, match=match):
        ffr.FixedFieldReaderFactory.from_positions(*fields)


def test_from_csv_with_widths(tmp_path):
    spec = tmp_path / 'spec.csv'
    spec.write_text(
        'name,width,type,na_values,description\n'
        'enterprise,1,int,,Fannie Mae or Freddie Mac\n'
        'record,8,,,"Record number, sequential"\n'
        'minority,1,int,9,Tract minority category\n'
        'rate,6,decimal,999.00|99.000,Rate\n',
        encoding='utf-8')
    for source in (spec, str(spec)):
        factory = ffr.FixedFieldReaderFactory.from_csv(source, separator=1)
        rows = list(factory.reader(
            [b'1 10000001 9 999.00', b'2 20000001 1 4.2500'], wholeline=True))
        assert rows == [
            (1, '10000001', None, None),
            (2, '20000001', 1, Decimal('4.2500')),
        ]
        assert rows[0]._fields == ('enterprise', 'record', 'minority', 'rate')


def test_from_csv_with_positions_and_types():
    spec = StringIO(
        'start,end,name\n'
        '3,3,status\n'
        '5,14,conditions\n')
    factory = ffr.FixedFieldReaderFactory.from_csv(
        spec, types={'conditions': str.split})
    row, = factory.reader([b'xx1 A01 B02   '])
    assert row == ('1', ['A01', 'B02'])


@pytest.mark.parametrize(('text', 'kwargs', 'match'), [
    ('width,type\n1,s\n', {}, 'no "name" column'),
    ('', {}, 'no "name" column'),
    ('name,type\na,s\n', {}, 'needs a "width" column'),
    ('name,start\na,1\n', {}, 'needs a "width" column'),
    ('name,start,end\na,1,2\n', {'separator': 1}, 'only applies to specs with widths'),
    ('name,width\na,x\n', {}, 'line 2 of the spec \\(field "a"\\)'),
    ('name,start,end\na,1,\n', {}, 'line 2 of the spec \\(field "a"\\)'),
    ('name,width\na,1\n', {'types': {'b': int, 'c': int}},
     'not in the spec: b, c'),
    ('name,width,type\na,1,bogus\n', {}, 'field "a" has type'),
    ('name,start,end\na,2,1\n', {}, 'ends \\(at 1\\) before it starts'),
])
def test_from_csv_invalid_raises(text, kwargs, match):
    with pytest.raises(ffr.InitError, match=match):
        ffr.FixedFieldReaderFactory.from_csv(StringIO(text), **kwargs)


@pytest.mark.parametrize('type', ['decimal', 'decimal:2'])
def test_bad_decimal_message(type):
    factory = ffr.FixedFieldReaderFactory(('price', 3, type))
    with pytest.raises(ffr.RowValueError) as info:
        list(factory.reader([b'1x2']))
    assert str(info.value) == (
        "Error at line 1: field 'price', value '1x2': can't convert it: "
        'not a valid decimal number')
