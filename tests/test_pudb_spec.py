"""Tests for examples/pudb_spec.py, on dictionary text laid out as
`pdftotext -layout` lays out FHFA's PUDB data dictionaries.

"""
import csv
import importlib.util
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest

import fixedfieldreader as ffr

_path = Path(__file__).parent.parent / 'examples' / 'pudb_spec.py'
_spec = importlib.util.spec_from_file_location('pudb_spec', _path)
pudb_spec = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pudb_spec)

# Columns of the layout: field number, width, header name, label, values and
# description.
COLUMNS = [0, 8, 14, 35, 62, 100]


def line(*cells, at=COLUMNS):
    """Lay out cells at the given columns, like pdftotext does."""
    text = ''
    for column, cell in zip(at, cells, strict=False):
        if cell:
            text = text.ljust(column) + cell
    return text


HEADINGS = line('Field #', 'Field', 'Header Name', 'Field Name', 'Values',
                'Description / Comments')

DICTIONARY = '\n'.join([
    'Federal Housing        Enterprise Public Use Database Data Dictionary',
    HEADINGS,
    line('', 'Width'),
    line('1', '1', 'enterprise', 'Enterprise Flag', '1 = Fannie Mae',
         'Flag identifying the Enterprise.'),
    line('', '', '', '', '2 = Freddie Mac'),
    line('2', '9', 'property_value', 'Property Value',
         '999999999 = Not available', 'Midpoint of a $10,000 interval.'),
    # A label that runs into the description column, without a gap.
    line('3', '6', 'points', 'Discount Points',
         '999999 = Not available/Not applicable Discount points are dollars.'),
    # A decimal field, and a category whose label has decimals in it.
    line('4', '6', 'rate_orig', 'Interest Rate', '99.000 = Missing'),
    line('5', '2', 'rate_cat', 'Interest Rate Category', '1 = < 3.00%'),
    line('', '', '', '', '99 = Missing'),
    '',
    'SF CTF                                                         3',
    HEADINGS,
    # Several fields in one row, with the other names on the next lines.
    line('6-8', '1', 'race1_borr,', 'Borrower Race', '1 = Asian'),
    line('', '', 'race2_borr,', '', '7 = Not applicable'),
    line('', '', 'race3_borr', '', '9 = Not available'),
    # A capitalized word that's part of the label, not the description.
    line('9', '1', 'ethnicity_borr', 'Borrower Ethnicity',
         '1 = Hispanic or Latino'),
    line('', '', '', '', '2 = Not Hispanic or Latino'),
    line('', '', '', '', '4 = Not applicable'),
    # A header name that wraps, and a width printed as "1.0".
    line('10', '1.0', 'county_lower_', 'Lower Mississippi Delta', '1 = Yes'),
    line('', '', 'ms_delta', 'County', '0 = No'),
    # A label that runs into the first code; its values start early.
    line('11', '1', 'seller_type', 'Type of Seller Institution1 = Bank',
         at=[0, 8, 14, 35]),
    line('', '', '', '', '9 = Other', at=[0, 8, 14, 35, 61]),
    # A decimal shown by example, and a field with no codes.
    line('12', '6', 'units', 'Units', 'Example of data format: 16.0 = units'),
    line('13', '8', 'tract', 'Census Tract'),
    'SF CTF                                                         4',
])


def rows_by_name(text=DICTIONARY):
    tables = pudb_spec.parse(text)
    assert list(tables) == ['SF CTF']
    return {row['name']: row for row in pudb_spec.spec_rows(tables['SF CTF'])}


def test_parse_fields():
    rows = rows_by_name()
    assert [row['number'] for row in rows.values()] == list(range(1, 14))
    assert rows['enterprise'] == {
        'name': 'enterprise', 'width': 1, 'type': 's', 'na_values': '',
        'number': 1, 'label': 'Enterprise Flag'}


@pytest.mark.parametrize(('name', 'type', 'na_values'), [
    ('property_value', 'int', '999999999'),
    ('points', 'int', '999999'),
    ('rate_orig', 'decimal', '99.000'),
    ('rate_cat', 's', '99'),
    ('race2_borr', 's', '7|9'),
    ('ethnicity_borr', 's', '4'),
    ('county_lower_ms_delta', 's', ''),
    ('seller_type', 's', ''),
    ('units', 'decimal', ''),
    ('tract', 's', ''),
])
def test_types_and_missing_values(name, type, na_values):
    row = rows_by_name()[name]
    assert (row['type'], row['na_values']) == (type, na_values)


def test_grouped_and_wrapped_names():
    rows = rows_by_name()
    assert [rows[f'race{i}_borr']['number'] for i in (1, 2, 3)] == [6, 7, 8]
    assert {rows[f'race{i}_borr']['label'] for i in (1, 2, 3)} == {
        'Borrower Race'}
    assert rows['county_lower_ms_delta']['width'] == 1
    assert rows['county_lower_ms_delta']['label'] == (
        'Lower Mississippi Delta County')
    assert rows['seller_type']['label'] == 'Type of Seller Institution'


def test_main_writes_specs_that_read_data(tmp_path, monkeypatch, capsys):
    dictionary = tmp_path / 'dictionary.txt'
    dictionary.write_text(DICTIONARY, encoding='utf-8')
    monkeypatch.setattr(
        'sys.argv', ['pudb_spec.py', str(dictionary), str(tmp_path / 'out')])
    pudb_spec.main()
    spec = tmp_path / 'out' / 'sf_ctf.csv'
    assert capsys.readouterr().out == (
        f'{spec}: 13 fields, 56 bytes per line\n')
    with spec.open(newline='') as file:
        header = next(csv.reader(file))
    assert header == pudb_spec.SPEC_COLUMNS
    factory = ffr.FixedFieldReaderFactory.from_csv(spec, separator=1)
    values = [
        '1', '999999999', '   250', '99.000', '99', '1', '7', '9', '2', '1',
        '9', '  16.0', '00010000']
    data = ' '.join(values)
    row, = factory.reader([data.encode()], wholeline=True)
    assert row == (
        '1', None, 250, None, None, '1', None, None, '2', '1', '9',
        Decimal('16.0'), '00010000')


def test_misnumbered_fields_exit(tmp_path):
    text = DICTIONARY.replace(line('4', '6', 'rate_orig', 'Interest Rate',
                                   '99.000 = Missing'), '')
    with pytest.raises(SystemExit, match='fields are numbered'):
        pudb_spec.check('SF CTF', rows_by_name(text).values())


def test_mismatched_group_names_exit():
    text = DICTIONARY.replace(line('', '', 'race3_borr', '', '9 = Not available'), '')
    with pytest.raises(SystemExit, match='field 6-8 has 2 names'):
        rows_by_name(text)


def test_no_tables_exit(tmp_path, monkeypatch):
    dictionary = tmp_path / 'other.txt'
    dictionary.write_text('Not a data dictionary\n', encoding='utf-8')
    monkeypatch.setattr(
        'sys.argv', ['pudb_spec.py', str(dictionary), str(tmp_path / 'out')])
    with pytest.raises(SystemExit, match='no tables found'):
        pudb_spec.main()


def test_pdf_goes_through_pdftotext(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=DICTIONARY)
    monkeypatch.setattr(subprocess, 'run', run)
    assert pudb_spec.dictionary_text('dictionary.pdf') == DICTIONARY
    assert calls == [['pdftotext', '-layout', 'dictionary.pdf', '-']]


@pytest.mark.parametrize(('error', 'match'), [
    (FileNotFoundError(), 'pdftotext not found'),
    (subprocess.CalledProcessError(1, 'pdftotext', stderr='I/O Error\n'),
     'pdftotext could not read dictionary.pdf: I/O Error$'),
])
def test_pdftotext_failures_exit(monkeypatch, error, match):
    def run(args, **kwargs):
        raise error
    monkeypatch.setattr(subprocess, 'run', run)
    with pytest.raises(SystemExit, match=match):
        pudb_spec.dictionary_text('dictionary.pdf')


@pytest.mark.parametrize('table', sorted(
    (Path(__file__).parent.parent / 'examples' / 'pudb' / '2024').glob('*.csv')))
def test_committed_specs_load(table):
    factory = ffr.FixedFieldReaderFactory.from_csv(table, separator=1)
    assert factory.names
