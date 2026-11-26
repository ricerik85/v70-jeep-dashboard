"""Execute compiled B03 instructions with synthetic CAN and display peripherals."""
from pathlib import Path
import hashlib
import json
import struct
import sys
import numpy as np
from unicorn import UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_PRIMASK

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "rom"))
from render_ui import DisplayHarness
from emulate_ui import Harness, REGS

ROM = (HERE / "V70-Jeep-B03.decoded.rom").read_bytes()
BUILD = json.loads((HERE / "build.json").read_text())
POLL = int(BUILD["symbols"]["jeep_poll"], 16)
STATE = 0x20004174
SAMPLES = STATE + 28
DIDS = [0x022a, 0x069e, 0x069f, 0x5043, 0x04fe]


def setup():
    h = DisplayHarness(rom=ROM)
    h.initialize_display()
    h.hooks[0x0800dce4] = lambda h: h.ret()
    h.hooks[0x08016a38] = lambda h: h.ret()
    h.call(0x0800ff88)
    h.clock = 200
    h.hooks[0x08008208] = lambda h: h.ret(h.clock & 0xffffffff)
    h.hooks[0x08012dc8] = lambda h: h.ret()
    h.call(0x0800f6f4, stop={0x08014178}, limit=10000000)
    route = bytearray(24)
    route[0:3] = bytes([8, 1, 1])
    route[4:7] = bytes([2, 0, 1])
    struct.pack_into('<IIIH', route, 8, 0x7e0, 0x7e8, 0x7e0, 40)
    h.uc.mem_write(0x20003af0, bytes(route))
    h.uc.mem_write(0x200039cb, bytes(range(10)))
    h.uc.mem_write(0x200039df, b'\xa5' * 80)
    h.uc.mem_write(0x20003ad9, b'\x7a' * 20)
    h.uc.mem_write(STATE + 180, b'\xc3' * 32)
    h.uc.mem_write(0x200036c8, b'\xff' * 750)
    for i, (idx, raw) in enumerate([(5, bytes([136,0,0,0])), (0x13,bytes([72,0,0,0])), (0x89,bytes([0x38,0xfe,0,0]))]):
        h.uc.mem_write(0x200036c8 + i*5, bytes([idx]) + raw)
    h.generic_calls = 0
    def generic(h):
        h.generic_calls += 1
        h.ret()
    h.hooks[0x08016e68] = generic
    h.filters = []
    def filter_record(h):
        h.filters.append(bytes(h.uc.mem_read(h.uc.reg_read(REGS[0]), 14)))
        h.ret()
    h.hooks[0x08007028] = filter_record
    h.transmissions = []
    h.responses = []
    h.send_success = True
    h.pending_flood = False
    h.delays = 0
    def delay(h):
        h.delays += h.uc.reg_read(REGS[0])
        h.clock += h.uc.reg_read(REGS[0])
        h.ret()
    h.hooks[0x0800819c] = delay
    def transmit(h):
        raw = bytes(h.uc.mem_read(h.uc.reg_read(REGS[1]), 20))
        h.transmissions.append(raw)
        if h.responses:
            h.uc.mem_write(0x20003090, h.responses[0])
            h.responses.pop(0)
            h.uc.mem_write(0x20003eb0, struct.pack('<HHHHI', 0, 1, 54, 0, 0x20003090))
        h.ret(0)
    h.hooks[0x08007334] = transmit
    h.hooks[0x0800745c] = lambda h: h.ret(int(h.send_success))
    h.hooks[0x08006ed0] = lambda h: h.ret()
    h.hooks[0x080099f4] = lambda h: h.ret(1)
    return h


def frame(signal, raw=85, service=None, dlc=8, wrong_ecu=False):
    did = DIDS[signal]
    data = bytes([6 if signal == 4 else 4, 0x62, did >> 8, did & 255, raw, 0, 0, 0])
    if service is not None:
        data = bytes(service).ljust(8, b'\0')
    return struct.pack('<IIBBB', (0x7e8 if signal < 3 else 0x7e9) + int(wrong_ecu), 0, 0, 0, dlc) + data + b'\0'


def sample(h, index):
    value, updated, status, raw, nrc, reason = struct.unpack('<iIBBBB', h.uc.mem_read(SAMPLES + index * 12, 12))
    return dict(value=value, updated=updated, status=status, raw=raw, nrc=nrc, reason=reason)


def transaction(h, index=0):
    h.uc.mem_write(STATE + 24, bytes([index]))
    h.clock += 100
    route = bytes(h.uc.mem_read(0x20003af0, 24))
    staging = bytes(h.uc.mem_read(0x200039cb, 10))
    normalized = bytes(h.uc.mem_read(0x200039df, 80))
    generic_cache = bytes(h.uc.mem_read(0x200036c8, 750))
    before = len(h.transmissions)
    h.call(POLL, limit=2000000)
    assert bytes(h.uc.mem_read(0x20003af0, 24)) == route
    assert bytes(h.uc.mem_read(0x200039cb, 10)) == staging
    assert bytes(h.uc.mem_read(0x200039df, 80)) == normalized
    assert bytes(h.uc.mem_read(0x200036c8, 750)) == generic_cache
    assert bytes(h.uc.mem_read(STATE + 180, 32)) == b'\xc3' * 32
    assert h.uc.reg_read(UC_ARM_REG_PRIMASK) == 0
    assert len(h.transmissions) == before + 1
    expected_filter = struct.pack('<HHHH', 0x7e8 << 5, 0, 0x7e8 << 5, 0)
    assert h.filters[-1][:8] == expected_filter
    outgoing = h.transmissions[-1]
    assert struct.unpack_from('<I', outgoing)[0] == (0x7e0 if index < 3 else 0x7e1)
    assert outgoing[11:19] == bytes([3, 0x22, DIDS[index] >> 8, DIDS[index] & 255, 0, 0, 0, 0])
    assert bytes(h.uc.mem_read(0x20003eb0,2)) == bytes(h.uc.mem_read(0x20003eb2,2))
    return sample(h,index)


def main():
    results = {}
    h = setup()
    for index, expected in enumerate([4930,340,21,45,45]):
        h.responses = [frame(index)]
        result = transaction(h,index)
        assert result['status'] == 0 and result['value'] == expected
        results[f'positive-{DIDS[index]:04x}'] = result
    h.call(0x0800f6f4,limit=10000000)
    h.save(HERE/'probe-values.png')
    for name, response, expected_status in [
        ('timeout',None,1), ('negative',frame(0,service=[3,0x7f,0x22,0x31]),3),
        ('pending',frame(0,service=[3,0x7f,0x22,0x78]),2),
        ('truncated',frame(0,dlc=3),4), ('wrong-ecu',frame(0,wrong_ecu=True),1),
        ('wrong-did',frame(0,service=[4,0x62,2,0x2b,55]),1),
        ('multiframe',frame(0,service=[0x10,10,0x62,2,0x2a,55]),4),
        ('zero-value',frame(0,raw=0),0)]:
        h=setup()
        h.responses=[] if response is None else [response]
        result=transaction(h)
        assert result['status']==expected_status,(name,result)
        if expected_status: assert result['value']==-2147483648
        else: assert result['value']==0
        assert h.delays<=40
        results[name]={'result':result,'delay_ticks':h.delays}
    h=setup();h.send_success=False
    result=transaction(h)
    assert result['status']==1 and h.delays==40
    results['transmit-timeout']={'delay_ticks':h.delays}
    for name,address,value in [('disconnected',0x20003af2,0),('extended',0x20003af5,1),
                               ('other-protocol',0x20003af1,3),('discovery',0x20003af6,8),
                               ('command-active',0x200000c5,0xad),('state-blocked',0x200000ba,3)]:
        h=setup();h.uc.mem_write(address,bytes([value]));h.call(POLL)
        assert h.generic_calls==1 and not h.transmissions
        results[name]={'generic_poller_called':True,'custom_transmissions':0}
    h=setup();h.responses=[frame(0)];transaction(h)
    before=len(h.transmissions);h.call(POLL)
    assert len(h.transmissions)==before
    h.clock+=1001;h.call(0x0800f6f4,limit=10000000);h.save(HERE/'probe-stale.png')
    results['throttle-and-expiry']={'throttle':True,'expiry_image':'probe-stale.png'}
    h=setup();h.uc.mem_write(0x20003af2,b'\0');h.call(POLL);h.call(0x0800f6f4,limit=10000000)
    assert struct.unpack('<I',h.uc.mem_read(STATE+8,4))[0]%2==0
    h.save(HERE/'probe-no-link.png')
    h.uc.mem_write(0x20004009,b'\x0d');h.call(0x08010624,limit=10000000)
    assert bytes(h.uc.mem_read(0x20004009,1))==b'\x0c'
    results['mode13-redirect']={'active_mode':12}
    h=setup()
    h.uc.mem_write(0x20003af2,b'\0')
    h.call(POLL)
    h.uc.mem_write(0x20003af2,b'\1')
    h.responses=[frame(0)]
    result=transaction(h)
    assert result['status']==0
    h.call(0x0800f6f4,limit=10000000)
    assert struct.unpack('<I',h.uc.mem_read(STATE+12,4))[0] == struct.unpack('<I',h.uc.mem_read(STATE+8,4))[0]
    results['disconnect-reconnect-render']={'passed':True}
    for name,kind in [('pending-flood','pending'),('unrelated-flood','unrelated'),
                      ('late-positive','late'),('leave-page','leave'),('generation-change','generation')]:
        h=setup()
        received=[]
        def receive(h):
            received.append(h.clock)
            if kind=='late': h.clock+=41
            if kind=='leave': h.uc.mem_write(0x20004009,b'\x0b')
            if kind=='generation': h.uc.mem_write(STATE+20,struct.pack('<I',99999))
            data=frame(0)
            if kind=='pending': data=frame(0,service=[3,0x7f,0x22,0x78])
            if kind=='unrelated': data=frame(0,wrong_ecu=True)
            h.uc.mem_write(h.uc.reg_read(REGS[0]),data)
            h.ret(1)
        h.hooks[0x0800c15c]=receive
        result=transaction(h)
        assert result['status']!=0,(name,result)
        assert len(received)<=40
        assert h.delays<=40
        results[name]={'received_frames':len(received),'status':result['status'],'delay_ticks':h.delays}
    h=setup();h.clock=0xfffffff0;h.responses=[frame(0)];transaction(h)
    assert sample(h,0)['status']==0
    results['tick-wrap']={'passed':True}
    h=setup()
    del h.hooks[0x08012dc8]
    h.call(0x08018760)
    h.uc.mem_write(0x200039b6,b'\x08'+bytes(20))
    for i,idx in enumerate([19,137,4,141,165]):
        h.uc.mem_write(0x2000400c+36*i+22,bytes([idx]))
    cache=bytes(h.uc.mem_read(0x200036c8,750))
    h.call(0x0800f6f4,stop={0x08014178},limit=10000000)
    assert bytes(h.uc.mem_read(0x200036c3,3))==bytes([5,19,137])
    assert bytes(h.uc.mem_read(0x20003589,1))==b'\x03'
    assert bytes(h.uc.mem_read(0x200036c8,750))==cache
    results['actual-queue-builder']={'queue':[5,19,137],'cache_preserved':True}
    report={'passed':True,'cases':results,'decoded_sha256':hashlib.sha256(ROM).hexdigest(),
            'scope':'Compiled Thumb code with real stock sender, raw receiver, staging and filters. LCD, CAN HAL, scheduler delay, tick and generic polling are simulated.',
            'hardware_tested':False}
    (HERE/'validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'passed':True,'cases':len(results),'decoded_sha256':report['decoded_sha256']}))


if __name__=='__main__': main()
