"""Tests for examples/cdc_mortality_spec.py, on record layout text laid out
as `pdftotext -layout` lays out NCHS's mortality record layouts.

"""
import csv
import importlib.util
import subprocess
from pathlib import Path

import pytest

import fixedfieldreader as ffr

_path = Path(__file__).parent.parent / 'examples' / 'cdc_mortality_spec.py'
_spec = importlib.util.spec_from_file_location('cdc_mortality_spec', _path)
cdc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cdc)

LAYOUT = '''\
                         2016
          Mortality Multiple Cause-of-Death Public Use Record

Tape              Field
Location   Size   Item and Code Outline

1-4        4      Reserved Positions
                  These positions are blank.

5          1      Resident Status
                  1      ...        Residents
                  4      ...        Foreign residents

5          1      Resident Status - Con.
                  Some more notes.

6-9        4      EDUCATION
6-7        2      Education (1989 revision)
                  00     ...        No formal education
                  99     ...        Not stated
8          1      Education (2003 revision)
                  9      ...        Unknown
9          1      Marital Status
                  U      ...        Marital Status unknown
10-11      2      Age Recode 12
                  01     ...        Under 1 year (includes not stated infant ages)
                  12     ...        Age not stated
                  Blank  ...        Age 1 year and over or not stated
12-14      3      358 Cause Recode
15-17      3      Hispanic Origin
                  100-199  ...      Non-Hispanic
                  996-999  ...      Unknown
                  000-999  ...      Not specified
18         1      Place of Injury for Causes W00-Y34, except Y06.- and Y07.-
19-26      8      ENTITY-AXIS CONDITIONS
19-22      4      1st Condition
23-30      4      2nd Condition
27-34      8      RECORD-AXIS CONDITIONS
27-30      4      1st Condition
31-34      4      2nd Condition
35         1      Decedent’s Status
                  9      ...        Blank

                  Tenth Revision 39 Selected Causes of Death
004      1           Malignant neoplasms (C00-C97)
'''


def test_parse_and_name_fields(capsys):
    rows = cdc.spec_rows(cdc.parse(LAYOUT))
    assert capsys.readouterr().err == (
        'warning: "2nd Condition" is at 23-30 but 4 bytes long; '
        'using 23-26\n')
    assert [(row['name'], row['start'], row['end'], row['na_values'])
            for row in rows] == [
        ('resident_status', 5, 5, ''),
        ('education_1989_revision', 6, 7, '99'),
        ('education_2003_revision', 8, 8, '9'),
        ('marital_status', 9, 9, 'U'),
        ('age_recode_12', 10, 11, '12'),
        ('cause_recode_358', 12, 14, ''),
        ('hispanic_origin', 15, 17, '996|997|998|999'),
        ('place_of_injury_for_causes_w00_y34', 18, 18, ''),
        ('entity_axis_conditions_1', 19, 22, ''),
        ('entity_axis_conditions_2', 23, 26, ''),
        ('record_axis_conditions_1', 27, 30, ''),
        ('record_axis_conditions_2', 31, 34, ''),
        ('decedents_status', 35, 35, ''),
    ]
    assert {row['type'] for row in rows} == {'s'}
    assert rows[0]['item'] == 'Resident Status'


def test_repeated_items_outside_groups_exit():
    layout = '5   1   Sex\n6   1   Sex\n'
    with pytest.raises(SystemExit, match='fields have the same names: sex'):
        cdc.spec_rows(cdc.parse(layout))


def test_repeated_items_in_other_groups_are_prefixed():
    layout = '1-2  2  FIRST\n1  1  Code\n2  1  Code\n3-4  2  SECOND\n3  1  Code\n'
    with pytest.raises(SystemExit, match='first_code'):
        cdc.spec_rows(cdc.parse(layout))
    layout = '1-2  2  FIRST\n1  1  Code\n3-4  2  SECOND\n3  1  Code\n'
    assert [row['name'] for row in cdc.spec_rows(cdc.parse(layout))] == [
        'first_code', 'second_code']


def test_main_writes_a_spec_that_reads_data(tmp_path, monkeypatch, capsys):
    layout = tmp_path / 'layout.txt'
    layout.write_text(LAYOUT, encoding='utf-8')
    spec = tmp_path / 'out' / 'spec.csv'
    monkeypatch.setattr('sys.argv', ['cdc_mortality_spec.py', str(layout),
                                     str(spec)])
    cdc.main()
    assert capsys.readouterr().out == (
        f'{spec}: 13 fields, ending at position 35\n')
    with spec.open(newline='') as file:
        assert next(csv.reader(file)) == cdc.SPEC_COLUMNS
    factory = ffr.FixedFieldReaderFactory.from_csv(spec)
    line = b'    1993U12113999 A01 B02 A01 B02 9'
    row, = factory.reader([line], wholeline=True)
    assert row == (
        '1', None, '3', None, None, '113', None, '', 'A01', 'B02', 'A01',
        'B02', '9')


def test_no_fields_exit(tmp_path, monkeypatch):
    layout = tmp_path / 'other.txt'
    layout.write_text('Not a record layout\n', encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['cdc_mortality_spec.py', str(layout),
                                     str(tmp_path / 'spec.csv')])
    with pytest.raises(SystemExit, match='no fields found'):
        cdc.main()


@pytest.mark.parametrize(('code', 'codes'), [
    ('9', ['9']),
    ('U', ['U']),
    ('Blank', []),
    ('096-099', ['096', '097', '098', '099']),
    ('000-999', []),
    ('A-9', []),
])
def test_codes(code, codes):
    assert cdc._codes(code) == codes


def test_pdf_goes_through_pdftotext(monkeypatch):
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, stdout=LAYOUT)
    monkeypatch.setattr(subprocess, 'run', run)
    assert cdc.layout_text('layout.pdf') == LAYOUT
    assert calls == [['pdftotext', '-layout', 'layout.pdf', '-']]


@pytest.mark.parametrize(('error', 'match'), [
    (FileNotFoundError(), 'pdftotext not found'),
    (subprocess.CalledProcessError(1, 'pdftotext', stderr='I/O Error\n'),
     'pdftotext could not read layout.pdf: I/O Error$'),
])
def test_pdftotext_failures_exit(monkeypatch, error, match):
    def run(args, **kwargs):
        raise error
    monkeypatch.setattr(subprocess, 'run', run)
    with pytest.raises(SystemExit, match=match):
        cdc.layout_text('layout.pdf')


@pytest.mark.parametrize('spec', sorted(
    (Path(__file__).parent.parent / 'examples' / 'cdc').glob('*.csv')))
def test_committed_specs_load(spec):
    assert ffr.FixedFieldReaderFactory.from_csv(spec).names
