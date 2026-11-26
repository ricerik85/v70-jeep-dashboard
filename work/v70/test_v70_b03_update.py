"""Offline protocol checks using an in-memory serial connection."""
import binascii
import contextlib
import hashlib
import io
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import v70_b03_update as updater


def reflected_crc(data):
    reversed_bytes = bytes(int(f'{byte:08b}'[::-1], 2) for byte in data)
    forward = binascii.crc_hqx(reversed_bytes, 0xffff)
    return int(f'{forward:016b}'[::-1], 2) ^ 0xffff


def reply(command, payload):
    body = b'$$' + struct.pack('<HH', len(payload) + 10, command) + payload
    return body + struct.pack('<H', reflected_crc(body)) + b'\r\n'


def parse_request(packet):
    assert packet[:2] == b'@@' and packet[-2:] == b'\r\n'
    length, command = struct.unpack_from('<HH', packet, 2)
    assert length == len(packet)
    assert struct.unpack_from('<H', packet, len(packet) - 4)[0] == reflected_crc(packet[:-4])
    return command, packet[6:-4]


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        self.now += duration


class FakeSerial:
    def __init__(self, clock, identity_overrides=None, inject=None):
        self.clock = clock
        self.identity_overrides = identity_overrides or {}
        self.inject = inject
        self.writes = []
        self.pending = b''
        self.blocks = {}
        self.queries = 0

    def reset_input_buffer(self):
        self.pending = b''

    def write(self, packet):
        command, payload = parse_request(packet)
        self.writes.append(bytes(packet))
        if command == 0x0103:
            self.queries += 1
            values = dict(updater.EXPECTED)
            if self.queries > 1 and len(self.blocks) == 52:
                values['rom_version'] = updater.TARGET_ROM
            values.update(self.identity_overrides)
            body = b''.join(values[key].encode('ascii').ljust(10, b'\0') for key in
                            ('product_type', 'product_subtype', 'rom_version', 'flash_version'))
            body += struct.pack('<HH', values['rom_chunk_size'], values['flash_chunk_size'])
            result = reply(0x0143, body)
        elif command in (0x0203, 0x0303):
            result = reply(command + 0x40, b'\0')
        elif command == 0x0403:
            file_type, sequence = struct.unpack_from('<BH', payload)
            assert file_type == 1 and len(payload) == 2051
            assert 0 <= sequence <= 51
            self.blocks[sequence] = payload[3:]
            result = reply(0x0443, b'\0' + struct.pack('<H', sequence))
        else:
            raise AssertionError(f'Unexpected command {command:#06x}')
        if self.inject:
            result = self.inject(command, payload, result, self)
        self.pending = result
        return len(packet)

    def flush(self):
        pass

    def read(self, requested):
        self.clock.now += 0.005
        length = min(requested, 7, len(self.pending))
        chunk, self.pending = self.pending[:length], self.pending[length:]
        return chunk


class DeviceSelectionTests(unittest.TestCase):
    def test_execution_requires_both_local_device_arguments(self):
        for extra in ([], ['--port', '/dev/test-reader'], ['--serial-number', 'TEST-READER']):
            with self.subTest(extra=extra), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    updater.parse_args(['--execute-b03-update', *extra])
                self.assertEqual(error.exception.code, 2)

    def test_offline_plan_needs_no_device_identity(self):
        args = updater.parse_args([])
        self.assertFalse(args.execute_b03_update)
        self.assertIsNone(args.port)
        self.assertIsNone(args.serial_number)

    def test_explicit_device_requires_exact_port_serial_and_usb_ids(self):
        args = updater.parse_args(['--execute-b03-update', '--port', '/dev/test-reader',
                                   '--serial-number', 'TEST-READER'])
        values = dict(device='/dev/test-reader', serial_number='TEST-READER',
                      vid=0x2e3c, pid=0x5740)
        selected = SimpleNamespace(**values)
        self.assertEqual(updater.select_port([selected], args.port, args.serial_number), args.port)
        for field, wrong in (('device', '/dev/another-reader'), ('serial_number', 'OTHER-READER'),
                             ('vid', 0x1234), ('pid', 0x1234)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                updater.select_port([SimpleNamespace(**dict(values, **{field: wrong}))],
                                    args.port, args.serial_number)
        for ports in ([], [selected, selected]):
            with self.subTest(count=len(ports)), self.assertRaises(ValueError):
                updater.select_port(ports, args.port, args.serial_number)


class B03UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = updater.validated_payload()

    def run_fake(self, connection):
        events = []
        def record(event, **fields):
            events.append({'event': event, **fields})
        self.events = events
        with patch.object(updater.time, 'monotonic', connection.clock.monotonic), \
             patch.object(updater.time, 'sleep', connection.clock.sleep), \
             contextlib.redirect_stdout(io.StringIO()):
            return updater.run_update(connection, self.payload, record)

    def test_package_and_exact_packet_plan(self):
        self.assertEqual(reflected_crc(b'123456789'), 0x906e)
        self.assertEqual(len(self.payload), 106496)
        self.assertEqual(hashlib.md5(self.payload).hexdigest(), '6205684d257c5ae0a525f4eeb1498e31')
        packets = list(updater.update_packets(self.payload))
        self.assertEqual(len(packets), 54)
        versions = parse_request(packets[0][2])
        self.assertEqual(versions, (0x0203, b'\1' + b'KW206RSAT\0' + b'4.5\0\0\0\0\0\0\0' +
                                   b'1.1.5\0\0\0\0\0' + b'1.0.4\0\0\0\0\0'))
        self.assertEqual(parse_request(packets[1][2]), (0x0303, struct.pack('<BI', 1, 106496)))
        self.assertEqual([item[1] for item in packets[2:]], list(range(52)))
        self.assertTrue(all(len(item[2]) == 2061 for item in packets[2:]))
        self.assertEqual(b''.join(parse_request(item[2])[1][3:] for item in packets[2:]), self.payload)

    def test_identity_mismatch_sends_no_update_commands(self):
        serial = FakeSerial(Clock(), identity_overrides={'product_subtype': '4.4'})
        with self.assertRaisesRegex(ValueError, 'identity/version mismatch'):
            self.run_fake(serial)
        self.assertEqual([parse_request(p)[0] for p in serial.writes], [0x0103])

    def test_wrong_ack_command_stops(self):
        def inject(command, payload, response, serial):
            return reply(0x0343, b'\0') if command == 0x0203 else response
        serial = FakeSerial(Clock(), inject=inject)
        with self.assertRaisesRegex(ValueError, 'acknowledgement command'):
            self.run_fake(serial)
        self.assertEqual([parse_request(p)[0] for p in serial.writes], [0x0103, 0x0203])

    def test_bad_ack_crc_stops(self):
        def inject(command, payload, response, serial):
            if command == 0x0203:
                damaged = bytearray(response)
                damaged[-4] ^= 1
                return bytes(damaged)
            return response
        serial = FakeSerial(Clock(), inject=inject)
        with self.assertRaisesRegex(ValueError, 'CRC mismatch'):
            self.run_fake(serial)
        self.assertEqual([parse_request(p)[0] for p in serial.writes], [0x0103, 0x0203])

    def test_rejected_ack_stops(self):
        def inject(command, payload, response, serial):
            return reply(0x0243, b'\x01') if command == 0x0203 else response
        serial = FakeSerial(Clock(), inject=inject)
        with self.assertRaisesRegex(RuntimeError, 'rejected command'):
            self.run_fake(serial)
        self.assertEqual([parse_request(p)[0] for p in serial.writes], [0x0103, 0x0203])

    def test_wrong_rom_sequence_stops(self):
        def inject(command, payload, response, serial):
            return reply(0x0443, b'\0' + struct.pack('<H', 4)) if command == 0x0403 else response
        serial = FakeSerial(Clock(), inject=inject)
        with self.assertRaisesRegex(ValueError, 'sequence mismatch'):
            self.run_fake(serial)
        self.assertEqual(len(serial.blocks), 1)
        self.assertFalse(any(e['event'] == 'transfer_complete' for e in self.events))

    def test_timeout_retries_identical_packet(self):
        dropped = False
        def inject(command, payload, response, serial):
            nonlocal dropped
            if command == 0x0403 and struct.unpack_from('<H', payload, 1)[0] == 7 and not dropped:
                dropped = True
                return b''
            return response
        serial = FakeSerial(Clock(), inject=inject)
        result = self.run_fake(serial)
        attempts = [p for p in serial.writes if parse_request(p)[0] == 0x0403 and
                    struct.unpack_from('<H', parse_request(p)[1], 1)[0] == 7]
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.assertEqual(result['rom_version'], '1.1.5')
        self.assertEqual(len([e for e in self.events if e['event'] == 'timeout']), 1)

    def test_three_timeouts_stop_without_later_commands(self):
        def inject(command, payload, response, serial):
            return b'' if command == 0x0303 else response
        serial = FakeSerial(Clock(), inject=inject)
        with self.assertRaises(TimeoutError):
            self.run_fake(serial)
        self.assertEqual([parse_request(p)[0] for p in serial.writes],
                         [0x0103, 0x0203, 0x0303, 0x0303, 0x0303])
        self.assertEqual(serial.writes[-1], serial.writes[-2])
        self.assertEqual(serial.writes[-2], serial.writes[-3])

    def test_complete_transfer_reassembles_all_52_chunks(self):
        serial = FakeSerial(Clock())
        result = self.run_fake(serial)
        self.assertEqual(result['rom_version'], '1.1.5')
        self.assertEqual(sorted(serial.blocks), list(range(52)))
        self.assertEqual(b''.join(serial.blocks[i] for i in range(52)), self.payload)
        self.assertEqual([parse_request(p)[0] for p in serial.writes],
                         [0x0103, 0x0203, 0x0303] + [0x0403] * 52 + [0x0103])
        self.assertEqual(len([e for e in self.events if e['event'] == 'transfer_complete']), 1)

    def test_posttransfer_query_timeout_preserves_completed_transfer(self):
        def inject(command, payload, response, serial):
            return b'' if command == 0x0103 and serial.queries > 1 else response
        serial = FakeSerial(Clock(), inject=inject)
        self.assertIsNone(self.run_fake(serial))
        self.assertEqual(len(serial.blocks), 52)
        self.assertEqual([parse_request(p)[0] for p in serial.writes],
                         [0x0103, 0x0203, 0x0303] + [0x0403] * 52 + [0x0103])
        self.assertEqual(self.events[-2]['event'], 'transfer_complete')
        self.assertEqual(self.events[-1]['event'], 'version_verification_pending')


if __name__ == '__main__':
    unittest.main()
