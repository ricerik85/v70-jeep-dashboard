"""Offline execution harness for isolated original display/resource routines.

No serial, USB, vehicle, or live hardware access is performed. External flash
reads are supplied from the decoded resource file. Hardware is abstracted.
"""
from pathlib import Path
import json
import struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS, UC_HOOK_CODE
from unicorn.arm_const import *

ROOT=Path(__file__).resolve().parents[1]
BASE=0x08006000
RETURN=0x0803f000
REGS=[UC_ARM_REG_R0,UC_ARM_REG_R1,UC_ARM_REG_R2,UC_ARM_REG_R3]


class Harness:
    def __init__(self, rom=None, fls=None):
        self.rom=rom or (ROOT/'KW206RSAT_148.rom.decoded.bin').read_bytes()
        self.fls=fls or (ROOT/'KW206RSAT_149.fls.decoded.bin').read_bytes()
        self.uc=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS)
        self.uc.mem_map(0x08000000,0x40000)
        self.uc.mem_write(BASE,self.rom)
        self.uc.mem_map(0x20000000,0x10000)
        self.uc.mem_map(0x40000000,0x40000)
        self.uc.mem_map(0xe000e000,0x2000)
        self.hooks={}
        self.stop_at={RETURN}
        self.stopped_at=None
        self.flash_reads=[]
        self.uc.hook_add(UC_HOOK_CODE,self._hook)

    def ret(self,value=None):
        if value is not None:self.uc.reg_write(UC_ARM_REG_R0,value)
        self.uc.reg_write(UC_ARM_REG_PC,self.uc.reg_read(UC_ARM_REG_LR))

    def _hook(self,uc,address,size,user=None):
        if address in self.stop_at:
            self.stopped_at=address
            uc.emu_stop()
        elif address in self.hooks:
            self.hooks[address](self)
        elif address==0x0801a870:
            dest,source,length=[uc.reg_read(r) for r in REGS[:3]]
            offset=source-0x4d000
            if not (0<=offset<=len(self.fls) and 0<=length<=len(self.fls)-offset):
                raise ValueError(f'Unmapped external flash read {source:#x}+{length:#x}')
            uc.mem_write(dest,self.fls[offset:offset+length])
            self.flash_reads.append((source,length))
            self.ret()

    def call(self,address,args=(),stack=(),stop=None,limit=2000000):
        self.stopped_at=None
        self.stop_at={RETURN}|set(stop or ())
        self.uc.reg_write(UC_ARM_REG_SP,0x2000e000)
        self.uc.reg_write(UC_ARM_REG_LR,RETURN|1)
        for i,value in enumerate(args):self.uc.reg_write(REGS[i],value)
        for i,value in enumerate(stack):self.uc.mem_write(0x2000e000+4*i,struct.pack('<I',value))
        self.uc.emu_start(address|1,0,count=limit)
        if self.stopped_at is None:
            raise RuntimeError(f'Execution limit reached at {self.uc.reg_read(UC_ARM_REG_PC):#x}')
        return self.uc.reg_read(UC_ARM_REG_R0)

    def initialize_data(self):
        self.call(0x080060ec,stop={0x080173e8})
        return bytes(self.uc.mem_read(0x20000000,0x5000))


if __name__=='__main__':
    h=Harness()
    ram=h.initialize_data()
    (ROOT/'rom/initialized-sram.bin').write_bytes(ram)
    result={'stopped_before_main':hex(h.stopped_at),'initial_sp':hex(struct.unpack_from('<I',h.rom)[0]),
            'font_descriptors':{hex(a):bytes(h.uc.mem_read(a,6)).hex() for a in [0x2000018c,0x20000192,0x20000198,0x2000019e]}}
    labels={}
    for idx in [0,1,2,122,136,234,877]:
        n=h.call(0x08014564,args=(3,idx,0x20008000))
        labels[str(idx)]={'length':n,'text':bytes(h.uc.mem_read(0x20008000,n)).decode('latin1')}
    result['labels']=labels
    print(json.dumps(result,indent=2))
    (ROOT/'rom/emulator-validation.json').write_text(json.dumps(result,indent=2)+'\n')
