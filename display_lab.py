"""Interactive Windows display tests. Only select modes advertised by the driver."""
import ctypes as ct
import json
from pathlib import Path
import struct
import subprocess
import sys
import time

DATA = Path(__file__).resolve().parent / 'dashboard-data' / 'display-profiles.json'


def displays():
    api = ct.windll.user32
    np, nm = ct.c_uint32(), ct.c_uint32()
    if api.GetDisplayConfigBufferSizes(2, ct.byref(np), ct.byref(nm)):
        raise RuntimeError('Cannot read the active Windows desktop')
    paths, modes = ct.create_string_buffer(np.value*72), ct.create_string_buffer(nm.value*64)
    if api.QueryDisplayConfig(2, ct.byref(np), ct.byref(paths), ct.byref(nm), ct.byref(modes), None):
        raise RuntimeError('Display configuration changed. Try again.')

    def name(kind, identity, size, offset):
        packet = ct.create_string_buffer(struct.pack('<II', kind, size)+identity, size)
        if api.DisplayConfigGetDeviceInfo(ct.byref(packet)):
            raise RuntimeError('Cannot identify connected displays')
        return packet.raw[offset:offset+(64 if kind==1 else 128)].decode('utf-16le').split(chr(0))[0]

    result = {}
    for i in range(np.value):
        path = paths.raw[i*72:(i+1)*72]
        source = name(1, path[:12], 84, 20)
        target = name(2, path[20:32], 420, 36)
        index, = struct.unpack_from('<I', path, 32)
        if source in result or index >= nm.value:
            result[source] = None
            continue
        n, d, w, h = struct.unpack_from('<IIII', modes, 64*index+32)
        result[source] = (target,w,h,n/d) if d and n else None
    return {k:v for k,v in result.items() if v}


def mode(device, index=-1):
    dm = ct.create_string_buffer(220)
    struct.pack_into('<H', dm, 68, 220)
    if ct.windll.user32.EnumDisplaySettingsW(ct.c_wchar_p(device), index, ct.byref(dm)):
        return dm
    if index == -1:
        raise RuntimeError('Display disconnected')


def dimensions(dm):
    width,height,flags,hz = struct.unpack_from('<IIII',dm,172)
    return width,height,hz


def available(device):
    result = {}
    for i in range(10000):
        dm = mode(device,i)
        if dm is None:
            break
        if struct.unpack_from('<I',dm,168)[0]==32 and not dm[180][0]&2:
            w,h,hz = dimensions(dm)
            if hz>1:
                result[f'{w} × {h}  ·  {hz} Hz'] = dm
    return result


def switch(device,dm,flags):
    buf = ct.create_string_buffer(dm.raw,len(dm))
    struct.pack_into('<I',buf,72,0x580000)
    code = ct.windll.user32.ChangeDisplaySettingsExW(ct.c_wchar_p(device),ct.byref(buf),None,flags,None)
    if code:
        raise RuntimeError(f'Windows rejected the display change ({code})')


def temporary(device,target,action):
    previous = mode(device)
    before = displays()[device]
    switch(device,target,2)
    try:
        switch(device,target,4)
        time.sleep(2)
        signal = displays()[device]
        w,h,hz = dimensions(target)
        if signal[:3] != (before[0],w,h) or int(signal[3]+.001) != hz:
            raise RuntimeError(f'Unexpected active HDMI signal {signal}. Check GPU scaling and refresh rate.')
        return action(signal)
    finally:
        switch(device,previous,4)
        time.sleep(2)
        restored = displays().get(device)
        if not restored or restored[:3]!=before[:3] or abs(restored[3]-before[3])>.01:
            raise RuntimeError('Check the restored mode in Windows Advanced display.')


def preview(signal,player,clip):
    text = '%s   %d × %d   %.3f Hz'%signal
    try:
        answer = subprocess.run([sys.executable,__file__,'--confirm',text],timeout=15)
    except subprocess.TimeoutExpired:
        return 'Timed out'
    if answer.returncode:
        return 'Declined'
    if clip:
        subprocess.run([player,'/new','/play','/fullscreen','/close',clip],check=True)
    return 'Confirmed'


def main():
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
    root = tk.Tk()
    root.title('Cinema • Display lab')
    if sys.argv[1:2]==['--confirm']:
        root.withdraw()
        raise SystemExit(0 if messagebox.askyesno('Confirm within 15 seconds',sys.argv[2]+'\nIs the projected image stable? Yes continues the test. No restores immediately.',default='no') else 1)
    try:
        screens = displays()
        if not screens:
            raise RuntimeError('Use an extended Windows desktop with an active HDMI display.')
        history = json.loads(DATA.read_text('utf8')) if DATA.exists() else []
    except Exception as exc:
        messagebox.showerror('Display lab',str(exc))
        return
    box = ttk.Frame(root,padding=18)
    box.pack(fill='both',expand=True)
    def label(text):
        ttk.Label(box,text=text,wraplength=570).pack(anchor='w',pady=4)
    def choices(values):
        field = ttk.Combobox(box,values=values,state='readonly',width=72)
        field.pack(fill='x')
        if values:
            field.current(0)
        return field
    label('Active signal • select the projector path (extended desktop only)')
    devices = list(screens)
    display = choices([d+'  '+('%s  %d × %d  %.3f Hz'%screens[d]) for d in devices])
    display.current(next((i for i,d in enumerate(devices) if 'altitude' in screens[d][0].lower()),0))
    label('Windows modes • 23 typically means 23.976. Confirm the measured signal.')
    timing = choices([])
    label('Link budget in Gbit/s • choose the lowest rating in the HDMI chain')
    budget = choices([18,24,32,40,48])
    estimate = ttk.Label(box)
    estimate.pack(anchor='w',pady=6)
    label('Select the clip layout for your records')
    layout = choices(['Titan Half SBS','Half SBS','Top / bottom','Raster 1080','Raster 4K','Sequential','Other'])
    modes = {}
    def update(event=None):
        if timing.get() in modes:
            w,h,hz = dimensions(modes[timing.get()])
            rate = w*h*hz*24/1e9
            estimate.config(text=f'RGB 8-bit active pixels ≈ {rate:.2f} Gbit/s • '+('over budget' if rate>int(budget.get()) else 'excludes blanking and encoding overhead'))
    def select(event=None):
        device = devices[display.current()]
        modes.clear()
        modes.update(available(device))
        timing.configure(values=list(modes))
        current = dimensions(mode(device))
        timing.set(next((k for k,v in modes.items() if dimensions(v)==current),''))
        last = next((r for r in reversed(history) if r['device']==device and r['target']==screens[device][0] and r['result']=='Pass'),None)
        if last and last['mode'] in modes:
            timing.set(last['mode'])
            budget.set(last['budget'])
            layout.set(last['layout'])
        update()
    display.bind('<<ComboboxSelected>>',select)
    for field in (timing,budget):
        field.bind('<<ComboboxSelected>>',update)
    select()
    label('Create custom timings manually in NVIDIA Control Panel first. Use 1920 × 2205 or 3840 × 4410 only for matching raster clips. This does not generate HDMI 3D signalling.')
    label('Put MPC-BE on the projector before playback. Confirm within 15 seconds or the previous mode returns. Close the player to restore. Close this lab before updating.')
    results = tk.Listbox(box,height=5,width=85)
    def row(r):
        results.insert(0,f"{r['target']} • {r['mode']} • {r['layout']} • {r['result']} • {r['notes']}")
    for r in history:
        row(r)
    def run(play):
        device = devices[display.current()]
        player = clip = None
        try:
            if play:
                player = filedialog.askopenfilename(title='Choose MPC-BE',filetypes=[('MPC-BE','mpc-be*.exe')])
                if not player:return
                clip = filedialog.askopenfilename(title='Choose clip',initialdir=str(DATA.parent/'3D-Tests'),filetypes=[('MKV','*.mkv')])
                if not clip:return
            if displays().get(device)!=screens[device]:
                raise RuntimeError('Display changed. Reopen the lab.')
            status = temporary(device,modes[timing.get()],lambda signal:preview(signal,player,clip))
            outcome = status
            if status=='Confirmed':
                ok = messagebox.askyesnocancel('Save result','Did this test work? Yes saves a pass, No records a failure.')
                if ok is None:return
                outcome = 'Pass' if ok else 'Fail'
            record = dict(device=device,target=screens[device][0],mode=timing.get(),budget=budget.get(),
                          layout=layout.get(),result=outcome,notes=notes.get(),time=time.time(),playback=play)
            DATA.parent.mkdir(exist_ok=True)
            tmp = DATA.with_suffix('.tmp')
            tmp.write_text(json.dumps(history+[record]),'utf8')
            tmp.replace(DATA)
            history.append(record)
            row(record)
        except Exception as exc:
            messagebox.showerror('Display test',str(exc))
    label('Test notes')
    notes = ttk.Entry(box)
    notes.pack(fill='x')
    ttk.Button(box,text='Test timing and restore',command=lambda:run(False)).pack(pady=5)
    ttk.Button(box,text='Play MKV and restore on player exit',command=lambda:run(True)).pack()
    label('Local results • last passing settings are selected on reopen')
    results.pack(fill='x')
    root.mainloop()


if __name__=='__main__':
    main()
