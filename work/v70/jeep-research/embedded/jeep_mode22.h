#ifndef JEEP_MODE22_H
#define JEEP_MODE22_H

#include <stddef.h>
#include <stdint.h>

/* Candidate definitions and fixtures: OBDb/Jeep-Grand-Cherokee,
 * CC-BY-SA-4.0. Exact vehicle support remains unverified.
 * This module parses supplied bytes only and performs no communication.
 */
enum jeep_signal {
    JEEP_OIL_PRESSURE,
    JEEP_VVT_OIL_PRESSURE,
    JEEP_VVT_OIL_TEMPERATURE,
    JEEP_TRANSMISSION_TEMPERATURE,
    JEEP_TRANSMISSION_TEMPERATURE_ALTERNATIVE,
    JEEP_SIGNAL_COUNT
};

enum jeep_status {
    JEEP_VALUE,
    JEEP_UNAVAILABLE,
    JEEP_PENDING,
    JEEP_NEGATIVE,
    JEEP_MALFORMED
};

enum jeep_reason {
    JEEP_REASON_NONE,
    JEEP_REASON_NO_FRAME,
    JEEP_REASON_ARGUMENT,
    JEEP_REASON_RECORD_SIZE,
    JEEP_REASON_IDENTIFIER_FORMAT,
    JEEP_REASON_REMOTE_FRAME,
    JEEP_REASON_CAN_IDENTIFIER,
    JEEP_REASON_DLC,
    JEEP_REASON_PCI,
    JEEP_REASON_TRUNCATED,
    JEEP_REASON_ECU,
    JEEP_REASON_SERVICE,
    JEEP_REASON_PAYLOAD_SIZE,
    JEEP_REASON_DID
};

enum jeep_unit {
    JEEP_UNIT_NONE,
    JEEP_UNIT_PSI_X100,
    JEEP_UNIT_KPA,
    JEEP_UNIT_CELSIUS
};

#define JEEP_RAW_RECORD_BYTES 20u
#define JEEP_NO_VALUE INT32_MIN

struct jeep_profile {
    uint16_t request_id;
    uint16_t response_id;
    uint16_t did;
    uint8_t positive_payload_bytes;
    enum jeep_unit unit;
    int32_t multiplier;
    int32_t offset;
};

struct jeep_result {
    enum jeep_status status;
    enum jeep_reason reason;
    enum jeep_unit unit;
    int32_t value;
    uint8_t raw;
    uint8_t nrc;
};

const struct jeep_profile *jeep_profile_for(enum jeep_signal signal);

/* Stock raw record: little-endian StdId at0, ExtId at4, IDE at8,
 * RTR at9, DLC at10, data[8] at11 and one unused trailing byte.
 * Supply NULL with length0 for no frame or timeout. Other non-20-byte
 * records are malformed. A value, unit and raw byte are valid ONLY when
 * status is JEEP_VALUE. Every other result carries JEEP_NO_VALUE and
 * JEEP_UNIT_NONE. NRC is meaningful for JEEP_PENDING or JEEP_NEGATIVE.
 * Unrelated ECU/service/DID, extended frames and RTR frames are unavailable.
 * Bad lengths, PCI, flag encodings and identifiers are malformed.
 * Padding after the declared single-frame payload is ignored.
 */
struct jeep_result jeep_parse_raw(enum jeep_signal signal,
                                  const uint8_t *record, size_t length);

#endif
