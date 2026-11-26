"""Install only the pinned B03 custom ROM on the verified KW206RSAT subtype 4.5.

Default operation is an offline plan. This tool has no generic flash mode,
network access, logo writer, firmware patching, or vehicle diagnostic commands.
"""
from pathlib import Path
import argparse
import hashlib
import json
import math
import struct
import time

from v70_inspect import crc_x25, decode_response, request

ROOT = Path(__file__).resolve().parent
IMAGE = ROOT / 'firmware-analysis/round2/candidate-b03/V70-Jeep-B03.rom'
RAW_SHA256 = 'bd19ea70088a88b129916382453543bfda11314e5633a424fc427428b380a6ba'
EXPECTED = {
    'product_type': 'KW206RSAT', 'product_subtype': '4.5',
    'rom_version': '1.1.5', 'flash_version': '1.0.4',
    'rom_chunk_size': 2048, 'flash_chunk_size': 4096,
}
TARGET_ROM = '1.1.5'


def frame(command, payload=b''):
    head = b'@@' + struct.pack('<HH', 10 + len(payload), command) + payload
    return head + struct.pack('<H', crc_x25(head)) + b'\r\n'


def validated_payload(path=IMAGE):
    raw = path.read_bytes()
    if len(raw) != 106544 or hashlib.sha256(raw).hexdigest() != RAW_SHA256:
        raise ValueError('ROM does not match the exact reviewed B03 package')
    if raw[-48:-32] != b'md5_check-v1.0.0':
        raise ValueError('Expected vendor footer is missing')
    payload = raw[:-48]
    if hashlib.md5(payload).hexdigest().encode('ascii') != raw[-32:]:
        raise ValueError('Vendor payload checksum mismatch')
    if len(payload) != 106496:
        raise ValueError('Unexpected transfer size')
    return payload


def update_packets(payload):
    def field(value):
        return value.encode('ascii').ljust(10, b'\0')
    versions = b'\x01' + b''.join(field(x) for x in
        ('KW206RSAT', '4.5', TARGET_ROM, '1.0.4'))
    yield 'versions', None, frame(0x0203, versions), 0x0243, 11, 2.5
    yield 'size', None, frame(0x0303, b'\x01' + struct.pack('<I', len(payload))), 0x0343, 11, 2.5
    chunk_size = EXPECTED['rom_chunk_size']
    for sequence, offset in enumerate(range(0, len(payload), chunk_size)):
        block = payload[offset:offset+chunk_size].ljust(chunk_size, b'\0')
        yield 'rom', sequence, frame(0x0403, b'\x01' + struct.pack('<H', sequence) + block), 0x0443, 13, 2.0


def validate_ack(data, command, length):
    if len(data) != length or data[:2] != b'$$' or data[-2:] != b'\r\n':
        raise ValueError('Invalid acknowledgement framing or length')
    if struct.unpack_from('<HH', data, 2) != (length, command):
        raise ValueError('Unexpected acknowledgement command')
    if crc_x25(data[:-4]) != struct.unpack_from('<H', data, length-4)[0]:
        raise ValueError('Acknowledgement CRC mismatch')
    if data[6] != 0:
        raise RuntimeError(f'Device rejected command {command:#06x}, status {data[6]}')
    return data[7:-4]


def exchange(connection, packet, timeout, max_length=54):
    deadline = time.monotonic() + timeout
    connection.reset_input_buffer()
    sent = connection.write(packet)
    if sent != len(packet):
        raise IOError('Incomplete serial write')
    connection.flush()
    received = bytearray()
    while time.monotonic() < deadline:
        received.extend(connection.read(64))
        if len(received) >= 4:
            if received[:2] != b'$$':
                raise ValueError('Unexpected serial response header')
            length = struct.unpack_from('<H', received, 2)[0]
            if not 10 <= length <= max_length:
                raise ValueError('Unexpected serial response size')
            if len(received) >= length:
                if len(received) != length:
                    raise ValueError('Unexpected extra serial response bytes')
                return bytes(received)
    raise TimeoutError(f'No complete reply, received {received.hex(" ")}')


def verify_identity(connection, required):
    response = exchange(connection, request('version'), 3.0)
    observed = decode_response('version', response)
    mismatches = {k: {'expected': v, 'observed': observed.get(k)}
                  for k, v in required.items() if observed.get(k) != v}
    if mismatches:
        raise ValueError(f'Device identity/version mismatch: {mismatches}')
    return observed


def run_update(connection, payload, record):
    record('preflight', device=verify_identity(connection, EXPECTED))
    for kind, sequence, packet, command, length, timeout in update_packets(payload):
        for attempt in range(1, 4):
            record('send', kind=kind, sequence=sequence, attempt=attempt,
                   command=f'{command-0x40:#06x}', bytes=len(packet),
                   packet_sha256=hashlib.sha256(packet).hexdigest())
            try:
                reply = exchange(connection, packet, timeout, max_length=length)
                extra = validate_ack(reply, command, length)
                if kind == 'rom' and extra != struct.pack('<H', sequence):
                    raise ValueError('ROM acknowledgement sequence mismatch')
                record('ack', kind=kind, sequence=sequence, attempt=attempt,
                       reply_hex=reply.hex(' '), extra_payload_hex=extra.hex())
                break
            except TimeoutError as exc:
                record('timeout', kind=kind, sequence=sequence, attempt=attempt, error=str(exc))
                if attempt == 3:
                    raise
            # Invalid responses or explicit errors stop immediately. Identical
            # packets are retried only after timeouts, as the stock flow permits.
        if kind == 'rom' and (sequence % 8 == 0 or sequence == 51):
            print(f'ROM blocks acknowledged: {sequence+1}/52', flush=True)
    record('transfer_complete', payload_bytes=len(payload), blocks=52)
    # The vendor flow has no finalization or reboot command. Query only.
    time.sleep(1)
    required = dict(EXPECTED, rom_version=TARGET_ROM)
    try:
        return verify_identity(connection, required)
    except (OSError, ValueError, TimeoutError) as exc:
        record('version_verification_pending', error=repr(exc))
        return None


def select_port(ports, device, serial_number):
    matches = [p for p in ports if p.device == device and
               p.vid == 0x2e3c and p.pid == 0x5740 and p.serial_number == serial_number]
    if len(matches) != 1:
        raise ValueError('Expected physical USB reader is not uniquely present')
    return matches[0].device


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute-b03-update', action='store_true')
    parser.add_argument('--port', help='Exact local USB serial port to open')
    parser.add_argument('--serial-number', help='Exact USB serial number of the intended reader')
    args = parser.parse_args(argv)
    if args.execute_b03_update and (not args.port or not args.serial_number):
        parser.error('--execute-b03-update requires --port and --serial-number')
    return args


def main():
    args = parse_args()
    payload = validated_payload()
    packets = list(update_packets(payload))
    plan = {'product_type': 'KW206RSAT', 'product_subtype': '4.5',
            'old_rom': '1.1.5', 'custom_build': 'B03', 'new_rom': TARGET_ROM, 'flash_version': '1.0.4',
            'raw_sha256': RAW_SHA256, 'payload_bytes': len(payload),
            'payload_sha256': hashlib.sha256(payload).hexdigest(),
            'chunk_size': 2048, 'chunks': math.ceil(len(payload)/2048),
            'first_commands_hex': [x[2].hex(' ') for x in packets[:2]],
            'last_sequence': packets[-1][1], 'last_packet_bytes': len(packets[-1][2])}
    if not args.execute_b03_update:
        print(json.dumps(plan, indent=2))
        return
    import serial
    from serial.tools import list_ports
    port = select_port(list_ports.comports(), args.port, args.serial_number)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    log_path = ROOT / f'b03-update-{stamp}.jsonl'
    with log_path.open('x', buffering=1) as log:
        def record(event, **fields):
            log.write(json.dumps({'time': time.time(), 'event': event, **fields})+'\n')
            log.flush()
        record('plan', **plan)
        connection = serial.Serial(port=None, baudrate=115200, bytesize=8, parity='N',
                                   stopbits=1, timeout=0.005, write_timeout=2,
                                   xonxoff=False, rtscts=False, dsrdtr=False, exclusive=True)
        connection.dtr = True
        connection.rts = True
        connection.port = port
        try:
            connection.open()
            result = run_update(connection, payload, record)
            if result is not None:
                record('post_transfer_identity', device=result, custom_build_verified=False)
                (ROOT / 'device-post-b03.json').write_text(json.dumps(result, indent=2)+'\n')
            status = 'transfer_acknowledged_identity_unchanged' if result else 'transfer_complete_version_verification_pending'
            print(json.dumps({'status': status, 'device': result, 'normal_boot_verified': False, 'custom_build_verified': False, 'log': str(log_path)}, indent=2))
        except BaseException as exc:
            record('stopped', error=repr(exc))
            print(f'Update stopped. Keep the reader connected. Log: {log_path}', flush=True)
            raise
        finally:
            if connection.is_open:
                connection.close()


if __name__ == '__main__':
    main()
