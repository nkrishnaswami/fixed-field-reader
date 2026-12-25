# Changelog

All notable changes to this project are documented here. The format is based
on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased] - 2.0.0

### Changed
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
