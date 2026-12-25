# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- API documentation, built with pdoc and published at
  https://nkrishnaswami.github.io/fixed-field-reader/. The docstrings are
  in Google style, and ruff's pydocstyle rules check that every public
  class and method has one.
- `examples/pudb_spec.py` reads the PUDB data dictionaries of releases
  before 2024 too (one PDF per table, without header names), naming fields
  from their labels, and `examples/pudb/2023` has the specs for 2023.

### Fixed
- `examples/pudb_spec.py` counts "Missing code" labels as missing, so the
  2024 census tract files' MSA code `00000` is read as `None`.

## [2.0.0] - 2026-12-25

### Added
- Field types: `'int'`, `'float'`, `'decimal'`, `'decimal:N'` (N implied
  decimal places), `'date:FORMAT'` and `'datetime:FORMAT'` (`strptime`
  formats), or any callable, which gets the field's stripped text. A
  blank field of these types is `None`.
- An optional fourth element of a field's descriptor lists values that
  mean missing, which are read as `None` (e.g. `'9'` for "not
  available").
- `RowValueError`, raised for a field that can't be converted or decoded.
  It follows `badlines`, like `RowLengthError`.
- `reader(..., encoding=...)` for files that aren't UTF-8. Undecodable
  bytes used to raise an uncaught `UnicodeDecodeError`.
- `FixedFieldReaderFactory(..., separator=N)` skips N bytes between
  fields, for files whose fields are separated by spaces.
- `FixedFieldReaderFactory.from_positions` takes fields' first and last
  positions, as record layouts give them, and skips the gaps.
- `FixedFieldReaderFactory.from_csv` reads a spec from a CSV file, with
  widths or positions, types and missing values.
- `examples/pudb_spec.py` makes CSV specs from FHFA Enterprise Public Use
  Database data dictionaries (2024 and later), and `examples/pudb/2024`
  has the specs for the 2024 release.
- `examples/cdc_mortality_spec.py` makes CSV specs from NCHS mortality
  multiple cause-of-death record layouts, and `examples/cdc` has the specs
  for 2016 and 2020.

### Changed
- A field type other than those above, or a width that isn't a positive
  integer, raises `InitError` when the factory is made. Other `struct`
  format characters (e.g. `'i'`) used to be accepted, then fail or
  misread lines.
- `FixedFieldReader` (the default, `usedict=False`) yields namedtuples. It
  used to yield one-shot generators, which could be read only once. Field
  names that aren't identifiers, or that repeat, get positional names
  (`_0`).
- `Error`, and so every exception the package raises, subclasses
  `Exception` rather than `BaseException`, so `except Exception` catches
  it.
- `RowLengthError` is raised `from` the underlying `struct.error`.
- Requires Python 3.11 or newer.
- Packaged with `pyproject.toml` and uv instead of `setup.py`; the tests
  run under pytest and are no longer installed with the package.

### Fixed
- `badlines='warn'` logs with `logger.warning` rather than the deprecated
  `logger.warn`.
- The example notebook's field layout matches the 2016 mortality file it
  reads. It used an older layout, so most fields were misaligned. It now
  also demonstrates positions, CSV specs, separators (on a PUDB sample),
  every field type, missing values, errors and encodings.

## [1.0.0] - 2019-03-17

First release.
