"""Build and verify the standalone decoder; never communicate with a device."""
from pathlib import Path
import hashlib
import json
import struct
import subprocess

HERE = Path(__file__).resolve().parent
WARNINGS = ['-Wall', '-Wextra', '-Wpedantic', '-Werror', '-Wconversion',
            '-Wshadow', '-Wstrict-prototypes', '-Wmissing-prototypes']
NATIVE = ['xcrun', 'clang', '-std=c11', *WARNINGS, '-O2',
          '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-g',
          'jeep_mode22.c', 'test_jeep_mode22.c', '-o', 'test_jeep_mode22']
THUMB = ['xcrun', 'clang', '--target=arm-none-eabi', '-mcpu=cortex-m3',
         '-mthumb', '-std=c11', '-Oz', '-ffreestanding', '-fno-builtin',
         '-fno-unwind-tables', '-fno-asynchronous-unwind-tables', *WARNINGS,
         '-c', 'jeep_mode22.c', '-o', 'jeep_mode22.thumb.o']


def object_sizes(path):
    data = path.read_bytes()
    assert data[:6] == b'\x7fELF\x01\x01'
    offset = struct.unpack_from('<I', data, 32)[0]
    stride, count, names_index = struct.unpack_from('<HHH', data, 46)
    sections = [struct.unpack_from('<10I', data, offset + i * stride)
                for i in range(count)]
    names_section = sections[names_index]
    names = data[names_section[4]:names_section[4] + names_section[5]]
    sizes = {}
    for entry in sections:
        name = names[entry[0]:].split(b'\0', 1)[0].decode()
        if entry[2] & 2:
            sizes[name] = entry[5]
    return sizes


def save_report(test_result):
    sizes = object_sizes(HERE / 'jeep_mode22.thumb.o')
    files = ['jeep_mode22.c', 'jeep_mode22.h', 'test_jeep_mode22.c',
             'fixture_cases.h', 'make_fixture_cases.py', 'run_checks.py',
             'README.txt', 'PROVENANCE.txt', 'jeep_mode22.thumb.o']
    report = dict(test_result)
    report.update({
        'scope': 'Standalone raw-frame decoder only. No acquisition integration, firmware patch, device or vehicle access.',
        'native_compile_command': NATIVE,
        'thumb_compile_command': THUMB,
        'compiler': subprocess.check_output(['xcrun', 'clang', '--version'],
                                             cwd=HERE, text=True).splitlines()[0],
        'sanitizers': ['address', 'undefined'],
        'thumb_allocated_section_bytes': sizes,
        'thumb_text_plus_rodata_bytes': sizes.get('.text', 0) + sizes.get('.rodata', 0),
        'thumb_linked': False,
        'test_coverage': [
            '23 source fixture positives and the same 23 with nonzero CAN padding',
            'Raw values 0 and 255 for all five profiles',
            'All 256 DLC and PCI values for each profile',
            'All 256 NRC bytes for each profile, including distinct pending 0x78',
            'Record sizes 0 through 19, 21 and SIZE_MAX; NULL and unaligned input',
            'Extended, remote, invalid flag, high identifier bits and wrong ECU cases',
            'Wrong service, each DID byte, negative requested service and exact payload length',
            'Read-only input checks and non-value sentinel checks after successful parses'
        ],
        'limits': [
            'Fixture vehicle engine and WK/WL platform are not identified.',
            'No timeout scheduler, CAN sender, receive integration, freshness policy or new gauge is implemented.',
            'Object sizes are before linking and include separate exception-index metadata.',
            'The decoder alone exceeds the reported 157-byte display-region reserve.'
        ],
        'sha256': {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
                   for name in files}
    })
    encoded = json.dumps(report, indent=2) + '\n'
    assert '\u2013' not in encoded and '\u2014' not in encoded
    (HERE / 'validation.json').write_text(encoded)
    return report


if __name__ == '__main__':
    subprocess.run(NATIVE, cwd=HERE, check=True)
    completed = subprocess.check_output([str(HERE / 'test_jeep_mode22')],
                                         cwd=HERE, text=True)
    result = json.loads(completed)
    assert result['status'] == 'passed'
    subprocess.run(THUMB, cwd=HERE, check=True)
    print(json.dumps(save_report(result), indent=2))
