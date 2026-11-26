"""Build a bounded diagnostic ROM from the pinned B02 image."""
from pathlib import Path
import hashlib
import json
import struct
import subprocess
import lief

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BASE = 0x08006000
ENTRY = 0x0800F6F4
REGIONS = [(ENTRY, 0x0800FF88), (0x08010130, 0x08010624)]
B02_SHA = "f362064c32b812b6649d085039a303984f3124b5955ed80c4e951b077c2cfd17"


def thumb_branch(source, target, link=True):
    offset = (target & ~1) - (source + 4)
    assert offset % 2 == 0 and -(1 << 24) <= offset < (1 << 24)
    value = offset & 0x1FFFFFF
    sign = (value >> 24) & 1
    j1 = 1 ^ ((value >> 23) & 1) ^ sign
    j2 = 1 ^ ((value >> 22) & 1) ^ sign
    return struct.pack("<HH", 0xF000 | (sign << 10) | ((value >> 12) & 0x3FF),
                       (0xD000 if link else 0x9000) | (j1 << 13) | (j2 << 11) | ((value >> 1) & 0x7FF))


def branch_addend(data, offset):
    a, b = struct.unpack_from("<HH", data, offset)
    sign = (a >> 10) & 1
    value = (sign << 24) | ((1 ^ ((b >> 13) & 1) ^ sign) << 23)
    value |= (1 ^ ((b >> 11) & 1) ^ sign) << 22
    value |= ((a & 0x3FF) << 12) | ((b & 0x7FF) << 1)
    return value - (1 << 25) if sign else value


def build():
    sources = [HERE / "jeep_probe.c", ROOT.parent.parent / "jeep-research/embedded/jeep_mode22.c"]
    objects = []
    for source in sources:
        output = HERE / (source.stem + ".o")
        subprocess.run(["xcrun", "clang", "--target=arm-none-eabi", "-mcpu=cortex-m3", "-mthumb", "-Oz",
                        "-ffreestanding", "-fno-builtin", "-fno-unwind-tables", "-fno-asynchronous-unwind-tables",
                        "-fno-stack-protector", "-fno-jump-tables", "-ffunction-sections", "-fdata-sections",
                        "-Wall", "-Wextra", "-Werror", "-c", str(source), "-o", str(output)], check=True)
        objects.append(lief.parse(str(output)))
    blocks = {}
    for index, obj in enumerate(objects):
        for section in obj.sections:
            if section.size and (section.name.startswith(".text.") or section.name.startswith(".rodata")):
                blocks[index, section.name] = [bytearray(section.content), section.alignment, None]
    cursors = [start for start, end in REGIONS]
    order = [(0, ".text.entry")] + sorted((key for key in blocks if key != (0, ".text.entry")), key=lambda key: -len(blocks[key][0]))
    for key in order:
        block, alignment, _ = blocks[key]
        for i, (_, end) in enumerate(REGIONS):
            start = (cursors[i] + alignment - 1) // alignment * alignment
            if start + len(block) <= end:
                blocks[key][2] = start
                cursors[i] = start + len(block)
                break
        else:
            raise ValueError(f"No audited space for {key}")
    symbols = {"__aeabi_memclr": 0x08006223}
    for index, obj in enumerate(objects):
        for symbol in obj.symbols:
            if symbol.section and (index, symbol.section.name) in blocks and symbol.name:
                symbols[symbol.name] = blocks[index, symbol.section.name][2] + symbol.value
    relocations = []
    for index, obj in enumerate(objects):
        for relocation in obj.relocations:
            key = (index, relocation.section.name)
            if key not in blocks:
                continue
            block, _, address = blocks[key]
            symbol = relocation.symbol
            if symbol.section and (index, symbol.section.name) in blocks:
                target = blocks[index, symbol.section.name][2] + symbol.value
            else:
                target = symbols[symbol.name]
            offset = relocation.address
            kind = str(relocation.type)
            if kind == "TYPE.ARM_ABS32":
                value = target + struct.unpack_from("<I", block, offset)[0]
                struct.pack_into("<I", block, offset, value)
            elif kind == "TYPE.ARM_THM_CALL":
                addend = branch_addend(block, offset)
                assert addend == -4
                block[offset:offset + 4] = thumb_branch(address + offset, target)
            else:
                raise ValueError(f"Unsupported relocation {kind}")
            relocations.append({"at": hex(address + offset), "kind": kind, "target": hex(target)})
    original = (ROOT / "candidate-b02/KW206RSAT_148.health-b02.decoded.rom").read_bytes()
    assert hashlib.sha256(original).hexdigest() == B02_SHA
    rom = bytearray(original)
    allowed = set()
    for start, end in REGIONS:
        rom[start - BASE:end - BASE] = bytes(end - start)
        allowed.update(range(start - BASE, end - BASE))
    for block, _, address in blocks.values():
        rom[address - BASE:address - BASE + len(block)] = block
    patches = [(0x08010640, 0x08010130, ENTRY), (0x08018172, 0x08016E68, symbols["jeep_poll"])]
    for source, before, after in patches:
        offset = source - BASE
        assert original[offset:offset + 4] == thumb_branch(source, before)
        rom[offset:offset + 4] = thumb_branch(source, after)
        allowed.update(range(offset, offset + 4))
    assert len(rom) == len(original)
    changes = {i for i, (a, b) in enumerate(zip(original, rom)) if a != b}
    assert changes <= allowed
    assert rom[:0x200] == original[:0x200]
    output = HERE / "V70-Jeep-B03.decoded.rom"
    output.write_bytes(rom)
    report = {"build": "B03 Jeep diagnostic", "base_sha256": B02_SHA,
              "decoded_sha256": hashlib.sha256(rom).hexdigest(), "module_bytes": sum(len(b[0]) for b in blocks.values()),
              "regions": [[hex(a), hex(b)] for a, b in REGIONS], "cursors": [hex(x) for x in cursors],
              "sections": {f"{k[0]}:{k[1]}": {"address": hex(v[2]), "bytes": len(v[0])} for k, v in blocks.items()},
              "symbols": {k: hex(v) for k, v in symbols.items() if not k.startswith("$")},
              "relocations": relocations, "changed_bytes": len(changes), "hardware_tested": False}
    (HERE / "build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ["build", "decoded_sha256", "module_bytes", "cursors"]}))
    return report


if __name__ == "__main__":
    build()
