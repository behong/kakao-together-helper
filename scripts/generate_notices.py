"""Collect upstream license files for the bundled runtime, without local paths."""
from importlib.metadata import distribution
from pathlib import Path
import sys


def main():
    target = Path(sys.argv[1])
    sections = [
        'Third-party runtime notices\n',
        'The project source is MIT licensed. Bundled runtimes retain their own licenses.\n'
        'Chromium distribution files are retained, including its ABOUT notices.\n'
        'Chromium: https://www.chromium.org/chromium-projects/\n',
    ]
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    if python_license.is_file():
        sections.append('=== Python ===\n' + python_license.read_text(encoding='utf-8'))
    for name in ('playwright', 'pyee', 'greenlet', 'customtkinter', 'darkdetect',
                 'packaging', 'typing-extensions', 'pyinstaller'):
        package = distribution(name)
        sections.append(f'=== {package.metadata["Name"]} {package.version} ===\n')
        seen = set()
        for entry in package.files or ():
            if not entry.name.lower().startswith(('license', 'copying', 'notice')):
                continue
            path = Path(package.locate_file(entry))
            if path.is_file():
                content = path.read_text(encoding='utf-8', errors='replace')
                if content not in seen:
                    seen.add(content)
                    sections.append(content)
        if not seen:
            raise RuntimeError(f'No upstream license file found for {name}')
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text('\n\n'.join(sections), encoding='utf-8')


if __name__ == '__main__':
    main()
