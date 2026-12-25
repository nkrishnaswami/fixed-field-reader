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


def test_skipped_field_numbers_warn(capsys):
    text = DICTIONARY.replace(line('4', '6', 'rate_orig', 'Interest Rate',
                                   '99.000 = Missing'), '')
    pudb_spec.check('SF CTF', list(rows_by_name(text).values()))
    assert capsys.readouterr().err == (
        'warning: SF CTF: no field numbered 4; check the spec against the '
        'data\n')
    rows = [{'number': n, 'name': f'f{n}'} for n in (1, 2, 11, 12)]
    pudb_spec.check('MF NFU', rows)
    assert 'no field numbered 3-10;' in capsys.readouterr().err


@pytest.mark.parametrize('numbers', [[1, 3, 2], [2, 3], [1, 1, 2]])
def test_misnumbered_fields_exit(numbers):
    rows = [{'number': n, 'name': f'f{i}'} for i, n in enumerate(numbers)]
    with pytest.raises(SystemExit, match='fields are numbered'):
        pudb_spec.check('SF CTF', rows)


def test_repeated_names_exit():
    rows = [{'number': n, 'name': name}
            for n, name in enumerate(['a', 'b', 'a', 'b', 'c'], 1)]
    with pytest.raises(SystemExit, match='fields have the same names: a, b;'):
        pudb_spec.check('SF CTF', rows)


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


# ---------------------------------------------------------------------------
# Dictionaries before 2024: one per table, with labels but no header names.

# Columns of the layout: field number, width, label, values and description.
# The "Values" heading is centered, to the right of where values start.
OLD_COLUMNS = [6, 23, 28, 67, 130]


def old_line(*cells):
    return line(*cells, at=OLD_COLUMNS)


OLD_HEADINGS = line('Field #', 'Field Width', 'Field Name', 'Values',
                    'Description / Comments', at=[0, 11, 40, 85, 130])


def old_dictionary(properties='Single-Family Properties',
                   file='Census Tract File'):
    """Return dictionary text before 2024 for one table."""
    titles = [
        '                    Enterprise Public Use Database',
        f'                    {properties}',
        f'                    {file}',
        '',
        '                    RELEASE OF 2023 DATA',
    ]
    return '\n'.join([
        'Enterprise Public Use Database Data Dictionary',
        f'{properties}',
        f'           {file.upper()}',
        '\f' + ' ' * 120 + 'Page 1',
        *titles,
        '     The file contains 2 fields. Note: Fields are separated by one',
        OLD_HEADINGS,
        '',
        # A label line after a gap that isn't the next row's, followed by
        # a description line.
        old_line('1', '1', 'Enterprise', '1 = Fannie Mae',
                 'Flag identifying the Enterprise.'),
        old_line('', '', '', '2 = Freddie Mac', 'More description.'),
        old_line('', '', 'Flag'),
        old_line('', '', '', '', 'Yet more.'),
        '',
        # A label that wraps, with an acronym, and a missing code.
        old_line('2', '5', 'Metropolitan Statistical Area (MSA)',
                 '00000 = Missing code', 'Five-digit code.'),
        old_line('', '', 'Code', '99999 = In a non-metropolitan area'),
        '',
        # A leading year, and a decimal example.
        # And one followed by a blank line.
        old_line('3', '6', '2020 Census Tract - Percent',
                 'Example of data format: 66.95 = 66.95 percent'),
        old_line('', '', '', '9999.0 = Not available'),
        old_line('', '', 'Minority'),
        '',
        # Parentheses that aren't an acronym, and a label after a comma.
        old_line('4', '9', "Borrower's (or Borrowers') Income, as",
                 '999999999 = Not available', 'Whole dollars.'),
        old_line('', '', 'reported', '', 'More description.'),
        old_line('', '', '', '', 'Yet more.'),
        # A label printed above its row's number, after the previous row's
        # description, with no blank line between.
        old_line('', '', 'Acquisition Unpaid Principal Balance',
                 '999999999 = Not available', 'The UPB.'),
        old_line('5', '9', '(UPB)', '', 'Rounded.'),
        '',
        # Several fields in one row; the label ends with their numbers.
        old_line('6-8', '1', 'Borrower Race', '1 = Asian'),
        old_line('', '', 'or National Origin 1-3', '9 = Not available'),
        # A page break, and a row on a page without headings.
        '\f' + ' ' * 120 + 'Page 2',
        *titles,
        '',
        old_line('9', '6', 'Loan-to-Value Ratio (LTV) at', '999.00 = Missing'),
        old_line('', '', 'Origination', '', 'The LTV.'),
        '',
        # A discontinued field, without a number: not part of field 9.
        old_line('', '1', 'Qualified Opportunity Zone (QOZ)', '1 = Yes',
                 'No longer published.'),
        old_line('', '', 'Census Tract', '0 = No'),
        '',
    ])


def old_rows(text=None):
    tables = pudb_spec.parse(text or old_dictionary())
    assert list(tables) == ['SF CTF']
    return pudb_spec.spec_rows(tables['SF CTF'])


def test_parse_dictionary_before_2024():
    rows = old_rows()
    assert [(row['number'], row['name'], row['width'], row['type'],
             row['na_values']) for row in rows] == [
        (1, 'enterprise_flag', 1, 's', ''),
        (2, 'msa_code', 5, 's', '00000'),
        (3, 'census_tract_percent_minority_2020', 6, 'decimal', '9999.0'),
        (4, 'borrowers_income', 9, 'int', '999999999'),
        (5, 'acquisition_upb', 9, 'int', '999999999'),
        (6, 'borrower_race_or_national_origin_1', 1, 's', '9'),
        (7, 'borrower_race_or_national_origin_2', 1, 's', '9'),
        (8, 'borrower_race_or_national_origin_3', 1, 's', '9'),
        (9, 'ltv_at_origination', 6, 'decimal', '999.00'),
    ]
    labels = {row['number']: row['label'] for row in rows}
    assert labels[1] == 'Enterprise Flag'
    assert labels[3] == '2020 Census Tract - Percent Minority'
    assert labels[2] == 'Metropolitan Statistical Area (MSA) Code'
    assert labels[4] == "Borrower's (or Borrowers') Income, as reported"
    assert labels[5] == 'Acquisition Unpaid Principal Balance (UPB)'
    assert labels[9] == 'Loan-to-Value Ratio (LTV) at Origination'


@pytest.mark.parametrize(('properties', 'file', 'table'), [
    ('Single-Family Properties', 'National File A', 'SF NFA'),
    ('Single-Family High-Cost Securitized Mortgages', 'National File C',
     'SF NFC'),
    ('Multifamily Properties', 'Census Tract File', 'MF CTF'),
    ('Multifamily Properties', 'National File--Property-Level Data',
     'MF NFP'),
    ('Multifamily Properties', 'National File--Unit Class-Level Data',
     'MF NFU'),
])
def test_tables_named_from_titles(properties, file, table):
    assert list(pudb_spec.parse(old_dictionary(properties, file))) == [table]


def test_untitled_dictionary_has_no_tables():
    text = old_dictionary().replace('Census Tract File', 'Other File')
    text = text.replace('CENSUS TRACT FILE', 'OTHER FILE')
    assert pudb_spec.parse(text) == {}


@pytest.mark.parametrize(('label', 'name'), [
    ('Enterprise Flag', 'enterprise_flag'),
    ('Debt-to-Income (DTI) Ratio', 'dti_ratio'),
    ('Loan-to-Value Ratio (LTV) at Origination, or Combined LTV (CLTV)',
     'ltv_at_origination'),
    ('Automated Underwriting System (AUS) Name', 'aus_name'),
    ('Area Median Family Income (2023)', 'area_median_family_income'),
    ('Borrower’s (or Borrowers’) Annual Income', 'borrowers_annual_income'),
    ('A (XYZ) label', 'a_label'),
    ('Manufactured Home – Land Property Interest',
     'manufactured_home_land_property_interest'),
    ('2010 Census Tract - Median Income', 'census_tract_median_income_2010'),
    ('Borrower Age 62 or older', 'borrower_age_62_or_older'),
])
def test_names_from_labels(label, name):
    assert pudb_spec._name(label) == name


def test_main_reads_dictionaries_before_2024(tmp_path, monkeypatch, capsys):
    paths = []
    for properties, file in [('Single-Family Properties', 'National File A'),
                             ('Multifamily Properties', 'Census Tract File')]:
        path = tmp_path / f'{len(paths)}.txt'
        path.write_text(old_dictionary(properties, file), encoding='utf-8')
        paths.append(str(path))
    out = tmp_path / 'out'
    monkeypatch.setattr('sys.argv', ['pudb_spec.py', *paths, str(out)])
    pudb_spec.main()
    assert capsys.readouterr().out == (
        f'{out / "sf_nfa.csv"}: 9 fields, 47 bytes per line\n'
        f'{out / "mf_ctf.csv"}: 9 fields, 47 bytes per line\n')
    factory = ffr.FixedFieldReaderFactory.from_csv(
        out / 'sf_nfa.csv', separator=1)
    data = '1 00000  66.95 999999999 000105000 1 2 9 080.00'
    row, = factory.reader([data.encode()], wholeline=True)
    assert row == ('1', None, Decimal('66.95'), None, 105000, '1', '2', None,
                   Decimal('80.00'))


def test_table_in_two_dictionaries_exits(tmp_path, monkeypatch):
    path = tmp_path / 'dictionary.txt'
    path.write_text(old_dictionary(), encoding='utf-8')
    monkeypatch.setattr('sys.argv', ['pudb_spec.py', str(path), str(path),
                                     str(tmp_path / 'out')])
    with pytest.raises(SystemExit, match='SF CTF is in another dictionary'):
        pudb_spec.main()


@pytest.mark.parametrize('table', sorted(
    (Path(__file__).parent.parent / 'examples' / 'pudb').glob('*/*.csv')))
def test_committed_specs_load(table):
    factory = ffr.FixedFieldReaderFactory.from_csv(table, separator=1)
    assert factory.names
