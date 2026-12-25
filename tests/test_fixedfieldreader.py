import logging
from io import BytesIO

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
