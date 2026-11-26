# V70 Jeep dashboard

Firmware research and a diagnostic dashboard for the V70 reader identified by its updater as **KW206RSAT, subtype 4.5**. B03 adds five candidate Jeep sensor requests so their responses can be compared with the vehicle's factory gauges before building a finished pressure and temperature dashboard.

The development target is a 2021 Grand Cherokee WK with the 3.6L V6. **B03 has been checked offline only.** Startup on the reader, physical CAN timing, support on that exact vehicle, and agreement with its factory gauges remain unverified. A matching response establishes framing and identity, not the accuracy of a proposed conversion.

The repository contains source, fixtures and recorded validation results. Firmware images, resource files, packaged updates, device identifiers, logs and photographs are excluded. Building the firmware requires three matching local inputs listed below. The standalone decoder tests can run without them.

The diagnostic page shows these five candidates. `A` is the first data byte after the positive response's service and two-byte identifier. Request and response CAN identifiers are standard 11-bit identifiers.

| Display | Request ID | Response ID | Diagnostic request | Conversion |
| --- | --- | --- | --- | --- |
| Oil pressure | `7E0` | `7E8` | `22 02 2A` | `A * 0.58` psi |
| VVT oil pressure | `7E0` | `7E8` | `22 06 9E` | `A * 4` kPa |
| VVT oil temperature | `7E0` | `7E8` | `22 06 9F` | `A - 64` degrees Celsius |
| Transmission A | `7E1` | `7E9` | `22 50 43` | `A - 40` degrees Celsius |
| Transmission B | `7E1` | `7E9` | `22 04 FE` | `A - 40` degrees Celsius |

The first four candidates require a positive diagnostic payload of exactly four bytes. `04FE` requires six bytes; only its first value byte is converted. Padding beyond the declared payload is ignored. Multi-frame replies are rejected by this decoder. The VVT qualifier is retained because equivalence to the factory oil-temperature display has not been established. The two transmission candidates remain separate.

Temperature display follows the reader's Fahrenheit/Celsius setting, using `F = C * 9 / 5 + 32`. Oil pressure is shown in psi; VVT pressure is shown in kPa. The footer uses the original coolant and module-voltage readers and follows their stock cache behavior. The custom five-second expiry policy applies to the five new candidates, not to those footer readings.

| Status | Meaning |
| --- | --- |
| `OK` | Matching ECU, service, identifier and payload length |
| `WAIT` | No usable response or no connection |
| `PEND` | Response-pending code `78` received before the transaction budget ended |
| `NRC` | Negative response; the last column shows its hexadecimal rejection code |
| `BAD` | Malformed or unsupported frame format |
| `OLD` | Previously valid value has exceeded the five-second age limit |

Missing and expired readings display `--`. A valid zero remains zero. The last column shows the raw value byte, except for pending or negative responses, where it shows the response code. `OK` is a parsing result, not an engine-health rating.

Generic polling runs first. One custom candidate is attempted every 100 scheduler ticks, nominally 0.5 seconds, cycling through all five. Each custom transaction has a 40-tick budget that includes transmission, plus a 40-attempt receive cap. Repeated pending replies do not extend the budget. The original sender independently limits its transmit checks to 40 ticks. These bounds depend on normal scheduler operation; physical timing has not been measured for B03.

Custom requests run only on the diagnostic page with an established standard CAN route. The previous route, exact filter and request buffer are restored afterward, and custom receive leftovers are discarded. Short critical sections protect sample publication and state initialization. The page's generic queue is fixed to coolant, intake temperature and module voltage. The added vehicle requests use service `22` to read data; they add no actuator, coding, security-access, session-change or ECU-write operations.

Recorded checks for the pinned B03 build include:

- **30 compiled firmware cases**, covering the five candidates, wrong ECU and identifier, negative and pending responses, malformed frames, deadline crossing, disconnect/reconnect, tick wrap, page changes, queue integrity and route restoration.
- **4,083 standalone decoder calls** with address and undefined-behavior sanitizers and compiler warnings treated as errors.
- **13 offline updater tests** covering explicit local device selection, identity checks, acknowledgement CRC and sequence checks, retries, and complete packet reassembly.
- Independent relocation, write-boundary, ABI and stack review. The module occupies 2,959 bytes across two existing display-code regions.

The firmware checks execute the compiled Thumb code with simulated peripherals. Recorded reports are in [validation](validation/). The probe replaces the B02 dashboard and redirects its single-value page to the diagnostic page. A pressure-focused dashboard remains a future interface target.

To build, use Python with the packages pinned in [work/v70/requirements.txt](work/v70/requirements.txt), plus Apple clang available through `xcrun` and Command Line Tools. The scripts currently use that macOS toolchain. For example, from the repository root:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r work/v70/requirements.txt
.venv/bin/python -B work/v70/jeep-research/embedded/run_checks.py
```

For a firmware build, supply these files locally under `work/v70/firmware-analysis/round2/`. They are ignored by Git and are not distributed here. The B02 base is a required existing artifact; this repository does not reconstruct it from the stock ROM.

| Relative input path | Bytes | SHA-256 |
| --- | ---: | --- |
| `KW206RSAT_148.rom.decoded.bin` | 106496 | `99634265498cc89c53b6ac007b429288d3b946fed5559ab23ffed0903a97f7fa` |
| `KW206RSAT_149.fls.decoded.bin` | 6733312 | `f87aa68eb31a4313f58ae13c36983e047868aab4c1f0f83e4e2b646165166807` |
| `candidate-b02/KW206RSAT_148.health-b02.decoded.rom` | 106496 | `f362064c32b812b6649d085039a303984f3124b5955ed80c4e951b077c2cfd17` |

Then run these commands from the repository root, in order:

```sh
.venv/bin/python -B work/v70/firmware-analysis/round2/candidate-b03/build.py
.venv/bin/python -B work/v70/firmware-analysis/round2/candidate-b03/verify.py
.venv/bin/python -B work/v70/firmware-analysis/round2/candidate-b03/package.py
.venv/bin/python -B work/v70/test_v70_b03_update.py
.venv/bin/python -B work/v70/v70_b03_update.py
```

The final command prints an offline plan and does not open a device. Expected output hashes for the recorded build are:

| Output | SHA-256 |
| --- | --- |
| Decoded B03 ROM | `f421f5bf8ed111cd9bc858664d3f0f7bc787cae5d778e90fa0f84188dc5ae841` |
| Packaged B03 ROM | `bd19ea70088a88b129916382453543bfda11314e5633a424fc427428b380a6ba` |

The updater accepts only the pinned package and checks product type, subtype, ROM/FLASH versions and chunk sizes. Its explicit `--execute-b03-update` mode also requires a locally supplied `--port` and `--serial-number`, with matching USB vendor/product identifiers. No personal device selection is stored in the public source. The expected identity is KW206RSAT subtype 4.5, ROM 1.1.5 and FLASH 1.0.4. The firmware still reports ROM 1.1.5, so an unchanged version response alone cannot prove that B03 booted.

Candidate definitions and fixtures derive from [OBDb/Jeep-Grand-Cherokee](https://github.com/OBDb/Jeep-Grand-Cherokee) under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The recorded 2021 fixtures do not identify engine or WK/WL platform. Exact source references and adaptations are documented in [PROVENANCE.txt](work/v70/jeep-research/embedded/PROVENANCE.txt). The package codec uses the published XXTEA research referenced in its source. Neither fixture coverage nor successful packaging establishes compatibility with another reader revision or vehicle.
