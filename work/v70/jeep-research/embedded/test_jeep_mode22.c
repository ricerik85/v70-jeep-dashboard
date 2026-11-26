#include "jeep_mode22.h"

#include <assert.h>
#include <stdio.h>
#include <string.h>

struct fixture {
    enum jeep_signal signal;
    uint16_t can_id;
    uint8_t dlc;
    uint8_t data[8];
    int32_t value;
    enum jeep_unit unit;
};

#include "fixture_cases.h"

static unsigned int cases;

static void write_le32(uint8_t *p, uint32_t value)
{
    p[0] = (uint8_t)value;
    p[1] = (uint8_t)(value >> 8);
    p[2] = (uint8_t)(value >> 16);
    p[3] = (uint8_t)(value >> 24);
}

static void make_record(enum jeep_signal signal, uint8_t raw, uint8_t record[20])
{
    const struct jeep_profile *p = jeep_profile_for(signal);
    assert(p != NULL);
    memset(record, 0, 20);
    write_le32(record, p->response_id);
    record[10] = (uint8_t)(p->positive_payload_bytes + 1u);
    record[11] = p->positive_payload_bytes;
    record[12] = 0x62;
    record[13] = (uint8_t)(p->did >> 8);
    record[14] = (uint8_t)p->did;
    record[15] = raw;
    record[16] = 0x81;
    record[17] = 0xfe;
}

static struct jeep_result check(enum jeep_signal signal, const uint8_t *record,
                                size_t length, enum jeep_status status,
                                enum jeep_reason reason)
{
    uint8_t before[20];
    struct jeep_result result;
    if (record != NULL && length == 20)
        memcpy(before, record, 20);
    result = jeep_parse_raw(signal, record, length);
    assert(result.status == status);
    assert(result.reason == reason);
    if (record != NULL && length == 20)
        assert(memcmp(record, before, 20) == 0);
    if (status != JEEP_VALUE) {
        assert(result.value == JEEP_NO_VALUE);
        assert(result.unit == JEEP_UNIT_NONE);
        assert(result.raw == 0);
    }
    ++cases;
    return result;
}

static void fixture_tests(void)
{
    size_t i;
    for (i = 0; i < sizeof(fixtures) / sizeof(fixtures[0]); ++i) {
        const struct fixture *f = &fixtures[i];
        uint8_t record[20] = {0};
        struct jeep_result result;
        write_le32(record, f->can_id);
        record[10] = f->dlc;
        memcpy(record + 11, f->data, 8);
        result = check(f->signal, record, 20, JEEP_VALUE, JEEP_REASON_NONE);
        assert(result.value == f->value && result.unit == f->unit);
        assert(result.raw == f->data[4] && result.nrc == 0);
        /* CAN padding and the unused trailing record byte are not payload. */
        memset(record + 11 + f->dlc, 0xa5, (size_t)(9u - f->dlc));
        record[10] = 8;
        result = check(f->signal, record, 20, JEEP_VALUE, JEEP_REASON_NONE);
        assert(result.value == f->value && result.unit == f->unit);
    }
}

static void edge_tests(void)
{
    static const int32_t low[] = {0, 0, -64, -40, -40};
    static const int32_t high[] = {14790, 1020, 191, 215, 215};
    unsigned int i, edge;
    for (i = 0; i < (unsigned int)JEEP_SIGNAL_COUNT; ++i) {
        for (edge = 0; edge < 2; ++edge) {
            uint8_t record[20];
            struct jeep_result result;
            make_record((enum jeep_signal)i, edge ? 255 : 0, record);
            result = check((enum jeep_signal)i, record, 20,
                           JEEP_VALUE, JEEP_REASON_NONE);
            assert(result.value == (edge ? high[i] : low[i]));
        }
    }
}

static void invalid_tests(enum jeep_signal signal)
{
    const struct jeep_profile *p = jeep_profile_for(signal);
    uint8_t record[20], unaligned[21], short_record[1] = {0};
    struct jeep_result result;
    unsigned int i;
    assert(p != NULL);
    make_record(signal, 51, record);
    for (i = 0; i < 20; ++i)
        (void)check(signal, short_record, i, JEEP_MALFORMED, JEEP_REASON_RECORD_SIZE);
    (void)check(signal, record, 21, JEEP_MALFORMED, JEEP_REASON_RECORD_SIZE);
    (void)check(signal, record, SIZE_MAX, JEEP_MALFORMED, JEEP_REASON_RECORD_SIZE);
    (void)check(signal, NULL, 0, JEEP_UNAVAILABLE, JEEP_REASON_NO_FRAME);
    (void)check(signal, NULL, 20, JEEP_MALFORMED, JEEP_REASON_ARGUMENT);
    memcpy(unaligned + 1, record, 20);
    result = check(signal, unaligned + 1, 20, JEEP_VALUE, JEEP_REASON_NONE);
    assert(result.raw == 51);
    for (i = 0; i < 256; ++i) {
        make_record(signal, 51, record);
        record[10] = (uint8_t)i;
        if (i < 1 || i > 8)
            (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_DLC);
        else if (i <= p->positive_payload_bytes)
            (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_TRUNCATED);
        else
            (void)check(signal, record, 20, JEEP_VALUE, JEEP_REASON_NONE);
    }
    for (i = 0; i < 256; ++i) {
        make_record(signal, 51, record);
        record[10] = 8;
        record[11] = (uint8_t)i;
        if (i < 1 || i > 7)
            (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_PCI);
        else if (i != p->positive_payload_bytes)
            (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_PAYLOAD_SIZE);
        else
            (void)check(signal, record, 20, JEEP_VALUE, JEEP_REASON_NONE);
    }
    make_record(signal, 51, record);
    record[8] = 4;
    write_le32(record + 4, p->response_id);
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_IDENTIFIER_FORMAT);
    record[8] = 1;
    (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_IDENTIFIER_FORMAT);
    record[8] = 0;
    record[9] = 2;
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_REMOTE_FRAME);
    record[9] = 1;
    (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_REMOTE_FRAME);
    record[9] = 0;
    write_le32(record, UINT32_C(0x800) | p->response_id);
    (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_CAN_IDENTIFIER);
    write_le32(record, (uint32_t)p->response_id ^ 1u);
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_ECU);
    write_le32(record, p->response_id);
    record[12] = 0x61;
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_SERVICE);
    record[12] = 0x62;
    record[13] ^= 1;
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_DID);
    record[13] ^= 1;
    record[14] ^= 1;
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_DID);
    make_record(signal, 51, record);
    record[10] = 4;
    record[11] = 3;
    record[12] = 0x7f;
    record[13] = 0x22;
    for (i = 0; i < 256; ++i) {
        record[14] = (uint8_t)i;
        result = check(signal, record, 20,
                       i == 0x78 ? JEEP_PENDING : JEEP_NEGATIVE, JEEP_REASON_NONE);
        assert(result.nrc == i);
    }
    record[14] = 0x31;
    record[13] = 0x21;
    (void)check(signal, record, 20, JEEP_UNAVAILABLE, JEEP_REASON_SERVICE);
    record[13] = 0x22;
    record[11] = 2;
    (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_PAYLOAD_SIZE);
    record[11] = 4;
    record[10] = 5;
    (void)check(signal, record, 20, JEEP_MALFORMED, JEEP_REASON_PAYLOAD_SIZE);
    /* Every error follows successful parses and must clear availability. */
}

int main(void)
{
    unsigned int i;
    uint8_t record[20];
    fixture_tests();
    edge_tests();
    for (i = 0; i < (unsigned int)JEEP_SIGNAL_COUNT; ++i)
        invalid_tests((enum jeep_signal)i);
    make_record(JEEP_OIL_PRESSURE, 1, record);
    assert(jeep_profile_for((enum jeep_signal)-1) == NULL);
    assert(jeep_profile_for(JEEP_SIGNAL_COUNT) == NULL);
    (void)check((enum jeep_signal)-1, record, 20, JEEP_MALFORMED, JEEP_REASON_ARGUMENT);
    (void)check(JEEP_SIGNAL_COUNT, record, 20, JEEP_MALFORMED, JEEP_REASON_ARGUMENT);
    printf("{\"status\":\"passed\",\"fixture_positives\":23,"
           "\"padded_fixture_positives\":23,\"raw_edge_cases\":10,"
           "\"total_parser_calls\":%u,\"hardware_tested\":false}\n", cases);
    return 0;
}
