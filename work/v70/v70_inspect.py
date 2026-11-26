"""Read V70 identity/version using the queries present in the vendor updater."""
from pathlib import Path
import argparse
import json
import struct
import time

READ_COMMANDS = {"version": (0x0103, 0x0143), "id": (0x0102, 0x0142)}

def crc_x25(data):
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8408 if crc & 1 else 0)
    return crc ^ 0xFFFF

def request(name):
    command = READ_COMMANDS[name][0]
    head = b"@@" + struct.pack("<HH", 10, command)
    return head + struct.pack("<H", crc_x25(head)) + b"\r\n"

def decode_response(name, data):
    if len(data) < 10 or data[:2] != b"$$" or data[-2:] != b"\r\n":
        raise ValueError("Invalid response framing")
    length, command = struct.unpack_from("<HH", data, 2)
    if length != len(data) or command != READ_COMMANDS[name][1]:
        raise ValueError("Unexpected response length or command")
    if crc_x25(data[:-4]) != struct.unpack_from("<H", data, len(data) - 4)[0]:
        raise ValueError("Response checksum mismatch")
    if name == "id":
        if len(data) != 22:
            raise ValueError("Unexpected identity length")
        return {"device_id_hex": data[6:18].hex()}
    if len(data) not in (50, 54):
        raise ValueError("Unexpected version length")
    result = dict(zip(("product_type", "product_subtype", "rom_version", "flash_version"),
                      [data[offset:offset + 10].split(b"\0", 1)[0].decode("ascii", errors="strict")
                       for offset in (6, 16, 26, 36)]))
    if len(data) == 54:
        result["rom_chunk_size"], result["flash_chunk_size"] = struct.unpack_from("<HH", data, 46)
    result["response_hex"] = data.hex(" ")
    return result

def query(port, name):
    import serial
    connection = serial.Serial(port=None, baudrate=115200, bytesize=8, parity="N",
                               stopbits=1, timeout=0.1, write_timeout=1,
                               xonxoff=False, rtscts=False, dsrdtr=False, exclusive=True)
    connection.dtr = True
    connection.rts = True
    connection.port = port
    connection.open()
    try:
        connection.reset_input_buffer()
        packet = request(name)
        connection.write(packet)
        connection.flush()
        received = bytearray()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            received.extend(connection.read(128))
            if len(received) >= 4 and received[:2] == b"$$":
                length = struct.unpack_from("<H", received, 2)[0]
                if length > 1024:
                    raise ValueError("Response length exceeds expected bounds")
                if len(received) >= length:
                    return decode_response(name, bytes(received[:length]))
        raise TimeoutError(f"No complete version response; received {bytes(received).hex(' ')}")
    finally:
        connection.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port")
    parser.add_argument("--query", choices=READ_COMMANDS, default="version")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    assert crc_x25(b"123456789") == 0x906E
    assert request("version").hex() == "40400a00030133d30d0a"
    assert request("id").hex() == "40400a000201ebca0d0a"
    if args.dry_run:
        print("Read-only request:", request(args.query).hex(" "))
    else:
        if not args.port:
            parser.error("--port is required")
        result = query(args.port, args.query)
        result["operation"] = "read-only " + args.query + " query"
        print(json.dumps(result, indent=2))
        if args.output:
            args.output.write_text(json.dumps(result, indent=2) + "\n")
