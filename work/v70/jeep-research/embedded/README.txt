Standalone Jeep Mode22 decoder

This directory contains a portable C11 parser for supplied 20-byte raw CAN
receive records from the V70's original firmware. It is a decoder only.
It does not send requests, receive from a device, modify firmware, schedule
polling, track freshness or add gauges. It is not integrated into the B02
firmware. The target 2021 WK 3.6L vehicle has not been tested.

Files

jeep_mode22.c and jeep_mode22.h contain the parser and five candidate profiles.
test_jeep_mode22.c and fixture_cases.h contain the standalone native tests.
make_fixture_cases.py can reconstruct the fixture header from ../fixtures.
run_checks.py repeats the native and freestanding builds and writes validation.json.
jeep_mode22.thumb.o is an unlinked Cortex-M3 Thumb object for size inspection.

Result contract

Call jeep_parse_raw(signal, record, length). A valid raw record is exactly
20 bytes. Byte offsets are described in the header; fields are read bytewise
so unaligned input is supported. NULL with length 0 means no frame or timeout.

Read value, unit and raw ONLY when status is JEEP_VALUE. The other outcomes
are JEEP_UNAVAILABLE, JEEP_PENDING, JEEP_NEGATIVE and JEEP_MALFORMED.
Every non-value carries INT32_MIN and JEEP_UNIT_NONE, so a missing reading
cannot be confused with valid zero pressure. NRC 0x78 is pending; other
correctly formed negative responses retain their NRC without a sensor value.

Wrong ECU, service or DID, extended frames and remote frames are unavailable.
Invalid record sizes, malformed PCI, truncated frames, incorrect payload
lengths, invalid flag encodings and out-of-range standard IDs are malformed.
This classification does not promise full validation of unrelated frames.
For example, a valid extended-frame flag is rejected before checking its DLC.

Scaling uses integers only:

0x022A: first data byte times 58, in hundredths of a psi.
0x069E: first data byte times 4, in kPa.
0x069F: first data byte minus 64, in degrees Celsius.
0x5043: first data byte minus 40, in degrees Celsius.
0x04FE: first of three data bytes minus 40, in degrees Celsius.

The first four profiles require a positive payload length of exactly 4;
0x04FE requires exactly 6. CAN padding after that payload is ignored.
These profiles reflect the cited source fixtures, not confirmed vehicle support.

Validation and build

On this Mac, run:

    python3 run_checks.py

The native build uses warnings as errors plus address and undefined-behavior
sanitizers. The tests cover all 23 fixture positives, padding, raw-value
edges, malformed inputs and typed negative responses. The same source also
compiles freestanding for Cortex-M3 Thumb at -Oz. Exact commands, hashes,
test count and section sizes are in validation.json.

For another C11 environment, compile jeep_mode22.c with the local compiler.
The parser uses only stdint.h and stddef.h, has no dynamic allocation and
does not call a runtime library. The test program additionally uses assert,
stdio and string functions.

The Thumb object contains 418 bytes of .text and 100 bytes of .rodata, plus
24 bytes of exception-index metadata. Its 518-byte code-and-profile total
already exceeds the reported 157-byte B02 display-region reserve. Acquisition
integration requires separately identified code space, shared-state handling,
bounded transaction timing and RAM budgeting. This object is not a patch.

Source attribution and fixture limitations are in PROVENANCE.txt.
