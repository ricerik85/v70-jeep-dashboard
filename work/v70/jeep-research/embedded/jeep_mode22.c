#include "jeep_mode22.h"

static const struct jeep_profile profiles[JEEP_SIGNAL_COUNT] = {
    {0x7e0, 0x7e8, 0x022a, 4, JEEP_UNIT_PSI_X100, 58, 0},
    {0x7e0, 0x7e8, 0x069e, 4, JEEP_UNIT_KPA, 4, 0},
    {0x7e0, 0x7e8, 0x069f, 4, JEEP_UNIT_CELSIUS, 1, -64},
    {0x7e1, 0x7e9, 0x5043, 4, JEEP_UNIT_CELSIUS, 1, -40},
    {0x7e1, 0x7e9, 0x04fe, 6, JEEP_UNIT_CELSIUS, 1, -40}
};

const struct jeep_profile *jeep_profile_for(enum jeep_signal signal)
{
    if ((unsigned int)signal >= (unsigned int)JEEP_SIGNAL_COUNT)
        return NULL;
    return &profiles[signal];
}

static uint32_t read_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static struct jeep_result no_value(enum jeep_status status,
                                   enum jeep_reason reason, uint8_t nrc)
{
    const struct jeep_result result = {
        status, reason, JEEP_UNIT_NONE, JEEP_NO_VALUE, 0, nrc
    };
    return result;
}

struct jeep_result jeep_parse_raw(enum jeep_signal signal,
                                  const uint8_t *record, size_t length)
{
    const struct jeep_profile *profile = jeep_profile_for(signal);
    const uint8_t *data;
    uint32_t std_id;
    uint8_t dlc, payload;
    struct jeep_result result;

    if (profile == NULL)
        return no_value(JEEP_MALFORMED, JEEP_REASON_ARGUMENT, 0);
    if (record == NULL) {
        if (length == 0)
            return no_value(JEEP_UNAVAILABLE, JEEP_REASON_NO_FRAME, 0);
        return no_value(JEEP_MALFORMED, JEEP_REASON_ARGUMENT, 0);
    }
    if (length != JEEP_RAW_RECORD_BYTES)
        return no_value(JEEP_MALFORMED, JEEP_REASON_RECORD_SIZE, 0);
    /* The stock CAN HAL uses IDE=0/4 and RTR=0/2. */
    if (record[8] != 0) {
        if (record[8] != 4)
            return no_value(JEEP_MALFORMED, JEEP_REASON_IDENTIFIER_FORMAT, 0);
        return no_value(JEEP_UNAVAILABLE, JEEP_REASON_IDENTIFIER_FORMAT, 0);
    }
    if (record[9] != 0) {
        if (record[9] != 2)
            return no_value(JEEP_MALFORMED, JEEP_REASON_REMOTE_FRAME, 0);
        return no_value(JEEP_UNAVAILABLE, JEEP_REASON_REMOTE_FRAME, 0);
    }
    std_id = read_le32(record);
    if (std_id > UINT32_C(0x7ff))
        return no_value(JEEP_MALFORMED, JEEP_REASON_CAN_IDENTIFIER, 0);
    dlc = record[10];
    if (dlc < 1 || dlc > 8)
        return no_value(JEEP_MALFORMED, JEEP_REASON_DLC, 0);
    data = record + 11;
    payload = data[0];
    if (payload < 1 || payload > 7)
        return no_value(JEEP_MALFORMED, JEEP_REASON_PCI, 0);
    if (payload >= dlc)
        return no_value(JEEP_MALFORMED, JEEP_REASON_TRUNCATED, 0);
    if (std_id != profile->response_id)
        return no_value(JEEP_UNAVAILABLE, JEEP_REASON_ECU, 0);
    if (data[1] == 0x7f) {
        if (payload != 3)
            return no_value(JEEP_MALFORMED, JEEP_REASON_PAYLOAD_SIZE, 0);
        if (data[2] != 0x22)
            return no_value(JEEP_UNAVAILABLE, JEEP_REASON_SERVICE, 0);
        return no_value(data[3] == 0x78 ? JEEP_PENDING : JEEP_NEGATIVE,
                        JEEP_REASON_NONE, data[3]);
    }
    if (data[1] != 0x62)
        return no_value(JEEP_UNAVAILABLE, JEEP_REASON_SERVICE, 0);
    if (payload != profile->positive_payload_bytes)
        return no_value(JEEP_MALFORMED, JEEP_REASON_PAYLOAD_SIZE, 0);
    if (data[2] != (uint8_t)(profile->did >> 8) ||
        data[3] != (uint8_t)profile->did)
        return no_value(JEEP_UNAVAILABLE, JEEP_REASON_DID, 0);

    result.status = JEEP_VALUE;
    result.reason = JEEP_REASON_NONE;
    result.unit = profile->unit;
    result.raw = data[4];
    result.nrc = 0;
    result.value = (int32_t)result.raw * profile->multiplier + profile->offset;
    return result;
}
