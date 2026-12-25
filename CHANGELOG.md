# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased] - 2.0.0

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
  reads. It used an older layout, so most fields were misaligned.

## [1.0.0] - 2019-03-17

First release.
