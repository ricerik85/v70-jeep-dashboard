"""Decode verified update payloads offline and verify exact package round trips."""

import hashlib
import json
import re
import struct
from pathlib import Path

from refinery.units.crypto.cipher.xxtea import XXTEA

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
KEY_WORDS = [0x00001494, 0x0000D65B, 0x05E2E03F, 0x00005426]
BLOCK_BYTES = 512
MARKER = b"md5_check-v1.0.0"
SOURCE = "https://www.pentestpartners.com/security-blog/turning-an-obd-ii-reader-into-a-usb-nfc-attack-tool/"


def transform(payload, decrypt=True):
    if len(payload) % BLOCK_BYTES:
        raise ValueError("Payload length must be a multiple of 512 bytes")
    cipher = XXTEA(struct.pack("<4I", *KEY_WORDS), None, big_endian=False, block_size=BLOCK_BYTES)
    apply = cipher.block_decrypt if decrypt else cipher.block_encrypt
    return b"".join(bytes(apply(payload[offset:offset + BLOCK_BYTES]))
                    for offset in range(0, len(payload), BLOCK_BYTES))


def decode_package(name):
    raw = (ROOT / "firmware-originals" / name).read_bytes()
    payload, footer = raw[:-48], raw[-48:]
    if footer[:16] != MARKER:
        raise ValueError("Unexpected package footer")
    if hashlib.md5(payload).hexdigest().encode() != footer[16:].lower():
        raise ValueError("Package checksum does not match")
    decoded = transform(payload)
    encoded = transform(decoded, decrypt=False)
    if encoded != payload:
        raise ValueError("Full-payload re-encoding did not match")
    reconstructed = encoded + MARKER + hashlib.md5(encoded).hexdigest().encode()
    if reconstructed != raw:
        raise ValueError("Full package reconstruction did not match")
    output = OUT / f"{name}.decoded.bin"
    output.write_bytes(decoded)
    (OUT / f"{name}.footer.bin").write_bytes(footer)
    strings = [(match.start(), match.group().decode())
               for match in re.finditer(rb"[\x20-\x7e]{5,}", decoded)]
    (OUT / f"{name}.strings.txt").write_text(
        "".join(f"{offset:08x} {text}\n" for offset, text in strings))
    result = {
        "input": name,
        "output": str(output),
        "raw_size": len(raw),
        "payload_size": len(payload),
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "decoded_sha256": hashlib.sha256(decoded).hexdigest(),
        "all_payload_bytes_roundtrip_match": encoded == payload,
        "complete_package_roundtrip_match": reconstructed == raw,
        "first_16_words_le": [hex(word) for word in struct.unpack("<16I", decoded[:64])],
        "printable_strings_count": len(strings),
    }
    print(json.dumps(result), flush=True)
    return result


if __name__ == "__main__":
    result = {
        "algorithm": "Corrected Block TEA (XXTEA)",
        "block_bytes": BLOCK_BYTES,
        "words_per_block": 128,
        "word_endianness": "little",
        "rounds_per_block": 6,
        "key_words": [hex(word) for word in KEY_WORDS],
        "published_key_source": SOURCE,
        "files": [decode_package(name) for name in ["KW206RSAT_148.rom", "KW206RSAT_149.fls"]],
    }
    (OUT / "decode-validation.json").write_text(json.dumps(result, indent=2))
