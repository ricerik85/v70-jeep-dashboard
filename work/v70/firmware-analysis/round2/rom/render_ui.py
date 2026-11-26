"""Capture isolated firmware drawing routines with a software LCD surface.

This executes original Thumb code and original font data. Peripheral drawing is
abstracted. Sample values are fixtures, never measurements from a vehicle.
"""
from pathlib import Path
import argparse
import json
import struct
import numpy as np
from PIL import Image
from emulate_ui import Harness, REGS, ROOT
from unicorn.arm_const import UC_ARM_REG_SP


class DisplayHarness(Harness):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.pixels=np.zeros((320,480),dtype=np.uint16)
        self.window=(0,0,0,0)
        self.cursor=0
        self.draw_calls=[]
        self.hooks.update({0x08016de4:self.set_window,0x08016a54:self.put_pixel,
                           0x0800da98:self.fill_rect,0x0800819c:lambda h:h.ret(),
                           0x08011bfc:self.blit})

    def regs(self):
        return [self.uc.reg_read(r) for r in REGS]

    def stack_args(self,n):
        return struct.unpack('<'+'I'*n,self.uc.mem_read(self.uc.reg_read(UC_ARM_REG_SP),4*n))

    def set_window(self,h):
        x,y,w,ht=self.regs()
        valid=w>0 and ht>0 and x+w<=480 and y+ht<=320
        if valid:self.window=(x,y,w,ht); self.cursor=0
        self.ret(int(valid))

    def put_pixel(self,h):
        x,y,w,ht=self.window
        if w and self.cursor<w*ht:
            self.pixels[y+self.cursor//w,x+self.cursor%w]=self.regs()[0]&0xffff
        self.cursor+=1
        self.ret()

    def fill_rect(self,h):
        x,y,w,ht=self.regs(); color=self.stack_args(1)[0]&0xffff
        self.draw_calls.append({'kind':'fill','rect':[x,y,w,ht],'color':hex(color)})
        if w and ht and x+w<=480 and y+ht<=320:
            self.pixels[y:y+ht,x:x+w]=color
        self.ret()

    def blit(self,h):
        x,y,w,ht=self.regs(); source,mode,stride=self.stack_args(3)
        offset=source-0x4d000
        if mode==2:offset+=2*(y*stride+x)
        if mode not in [0,1,2]:raise ValueError(f'Unimplemented image mode {mode}')
        step=stride if mode==2 else w
        self.draw_calls.append({'kind':'image','rect':[x,y,w,ht],'source':hex(source),'mode':mode,'stride':stride})
        for row in range(ht):
            begin=offset+row*step*2
            values=np.frombuffer(self.fls[begin:begin+2*w],dtype='<u2')
            if len(values)!=w:raise ValueError('Image range outside decoded resources')
            self.pixels[y+row,x:x+w]=values
        self.ret()

    def initialize_display(self):
        self.initialize_data()
        self.call(0x08011e20)
        self.uc.mem_write(0x2000300a,b'\x03')

    def save(self,path):
        p=self.pixels.astype(np.uint32)
        rgb=np.stack((((p>>11)&31)*255//31,((p>>5)&63)*255//63,(p&31)*255//31),axis=-1).astype(np.uint8)
        Image.fromarray(rgb).save(path)


def render_list(rom=None,fls=None):
    h=DisplayHarness(rom=rom,fls=fls)
    h.initialize_display()
    # Explicit supported-data and value fixtures for this isolated display test.
    ids=[0x05,0x13,0xa5,0x89,0x04]
    samples={0x05:'96',0x13:'32',0xa5:'104',0x89:'14.2',0x04:'24'}
    h.uc.mem_write(0x20003586,bytes([len(ids)]))
    h.uc.mem_write(0x2000358e,bytes(ids))
    h.uc.mem_write(0x20003af2,b'\x01')
    def fixture_value(h):
        idx,dest,*_=h.regs()
        value=samples[idx].encode()+b'\x00'
        h.uc.mem_write(dest,value)
        h.ret(1)
    h.hooks[0x080148b0]=fixture_value
    h.call(0x0801adec,stop={0x0801b464},limit=10000000)
    return h,{'kind':'isolated original list renderer','fixture_values':samples,
              'hardware_validation':False,'draw_calls':h.draw_calls,'flash_reads':len(h.flash_reads)}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--rom');p.add_argument('--fls');p.add_argument('--out',required=True)
    args=p.parse_args()
    h,report=render_list(rom=Path(args.rom).read_bytes() if args.rom else None,
                         fls=Path(args.fls).read_bytes() if args.fls else None)
    path=Path(args.out);path.parent.mkdir(parents=True,exist_ok=True)
    h.save(path)
    path.with_suffix('.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'image':str(path),'flash_reads':len(h.flash_reads),'draw_calls':len(h.draw_calls)}))
