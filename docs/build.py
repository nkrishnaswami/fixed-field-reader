"""Build the API documentation with pdoc, into docs/_build or the directory
given.

    uv run docs/build.py [OUTPUT_DIR]
"""
import sys
from pathlib import Path

import pdoc
import pdoc.render

# The package's public names are all re-exported by the package (its
# `__all__`), so the package alone is documented; its submodules are
# excluded rather than documenting the same classes twice.
MODULES = [
    'fixedfieldreader',
    '!fixedfieldreader.error',
    '!fixedfieldreader.fixedfieldreader',
]

# "View source" links point at the code on GitHub's main branch.
SOURCE_URL = (
    'https://github.com/nkrishnaswami/fixed-field-reader/blob/main/'
    'fixedfieldreader/'
)


def main():
    output = Path(sys.argv[1] if len(sys.argv) > 1 else 'docs/_build')
    pdoc.render.configure(
        docformat='google',
        edit_url_map={'fixedfieldreader': SOURCE_URL},
        footer_text='fixedfieldreader',
    )
    pdoc.pdoc(*MODULES, output_directory=output)
    print(f'Wrote {output}/index.html')


if __name__ == '__main__':
    main()
