"""Generate Windows PE metadata from the application's canonical version."""
from pathlib import Path
import re
import runpy
import sys

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable,
    VarFileInfo, VarStruct, VSVersionInfo,
)

PROJECT_NAME = 'KakaoTogether Helper'


def main():
    root = Path(__file__).resolve().parents[1]
    version = runpy.run_path(str(root / 'app/__init__.py'))['__version__']
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('A numeric major.minor.patch release version is required.')
    numbers = tuple(int(part) for part in version.split('.')) + (0,)
    if any(number > 65535 for number in numbers):
        raise ValueError('Windows version components must fit unsigned 16-bit integers.')
    fields = {
        'CompanyName': 'behong',
        'FileDescription': PROJECT_NAME,
        'FileVersion': version,
        'InternalName': 'KakaoTogetherV2',
        'LegalCopyright': 'Copyright (c) 2026 behong. MIT License.',
        'OriginalFilename': 'KakaoTogetherV2.exe',
        'ProductName': PROJECT_NAME,
        'ProductVersion': version,
    }
    resource = VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0,
                          OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
        kids=[StringFileInfo([StringTable('040904B0', [
            StringStruct(key, value) for key, value in fields.items()
        ])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])],
    )
    target = Path(sys.argv[1])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(str(resource), encoding='utf-8')


if __name__ == '__main__':
    main()
