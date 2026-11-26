"""Extract the selected expected values directly from the local source fixtures."""
from pathlib import Path
from decimal import Decimal
import re
HERE = Path(__file__).resolve().parent
profiles = [
 ('JEEP_OIL_PRESSURE', '7E0.7E8.22022A.yaml', 'JEEP_UNIT_PSI_X100', 100),
 ('JEEP_VVT_OIL_PRESSURE', '7E0.7E8.22069E.yaml', 'JEEP_UNIT_KPA', 1),
 ('JEEP_VVT_OIL_TEMPERATURE', '7E0.7E8.22069F.yaml', 'JEEP_UNIT_CELSIUS', 1),
 ('JEEP_TRANSMISSION_TEMPERATURE', '7E1.7E9.225043.yaml', 'JEEP_UNIT_CELSIUS', 1),
 ('JEEP_TRANSMISSION_TEMPERATURE_ALTERNATIVE', '7E1.7E9.2204FE.yaml', 'JEEP_UNIT_CELSIUS', 1),
]
lines = ['/* Selected OBDb/Jeep-Grand-Cherokee 2021 fixtures, CC-BY-SA-4.0. */',
         'static const struct fixture fixtures[] = {']
count = 0
for signal, filename, unit, scale in profiles:
    source = (HERE.parent/'fixtures'/filename).read_text()
    pairs = re.findall(r'GRANDCHEROKEE_\w+: ([\d.-]+)\s+response: [\'\"]?([0-9A-F]+)', source)
    assert pairs
    for expected, frame in pairs:
        can_id = int(frame[:3],16)
        data = bytes.fromhex(frame[3:])
        value = Decimal(expected)*scale
        assert value == int(value) and 1 <= len(data) <= 8
        values = ', '.join(f'0x{x:02x}' for x in data)
        lines.append(f'    {{{signal}, 0x{can_id:x}, {len(data)}, {{{values}}}, {int(value)}, {unit}}},')
        count += 1
assert count == 23
lines += ['};', '']
(HERE/'fixture_cases.h').write_text('\n'.join(lines))
print(count)
