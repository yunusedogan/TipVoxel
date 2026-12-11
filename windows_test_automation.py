"""Diagnostic-only Win32 input automation. No GUI/scientific imports.

The controller owns at most one synthetic left-button press. Only the explicit
Windows acceptance command can start a helper; never used by production code.
"""
import ctypes as c
import math
import os
import sys
import time
from contextlib import contextmanager
from spanning_test_geometry import AutomationAbort, monitor_signature, shared_edge


class InputError(RuntimeError):
    pass


def input_types(pointer_bytes):
    """Fixed Windows ABI (LONG/DWORD are 32-bit even on 64-bit Windows)."""
    ptr={4:c.c_uint32,8:c.c_uint64}[pointer_bytes]
    class Mouse(c.Structure):
        _fields_=[('dx',c.c_int32),('dy',c.c_int32),('mouseData',c.c_uint32),('dwFlags',c.c_uint32),('time',c.c_uint32),('dwExtraInfo',ptr)]
    class Keyboard(c.Structure):
        _fields_=[('wVk',c.c_uint16),('wScan',c.c_uint16),('dwFlags',c.c_uint32),('time',c.c_uint32),('dwExtraInfo',ptr)]
    class Hardware(c.Structure):
        _fields_=[('uMsg',c.c_uint32),('wParamL',c.c_uint16),('wParamH',c.c_uint16)]
    class Union(c.Union):
        _fields_=[('mi',Mouse),('ki',Keyboard),('hi',Hardware)]
    class Input(c.Structure):
        _anonymous_=('data',);_fields_=[('type',c.c_uint32),('data',Union)]
    return Mouse,Input


def bounds(monitors):
    return (min(m['monitor_rect'][0] for m in monitors),min(m['monitor_rect'][1] for m in monitors),max(m['monitor_rect'][2] for m in monitors),max(m['monitor_rect'][3] for m in monitors))


def in_rect(point,rect):
    return rect[0]<=point[0]<rect[2] and rect[1]<=point[1]<rect[3]


def visible(point,monitors):return any(in_rect(point,m['monitor_rect']) for m in monitors)


def normalized(point,rect):
    if not in_rect(point,rect):raise InputError('Cursor outside virtual desktop')
    return tuple(round(65535*(point[i]-rect[i])/max(1,rect[i+2]-rect[i]-1)) for i in (0,1))


def near(a,b,tolerance=2):return max(abs(x-y) for x,y in zip(a,b))<=tolerance


def steps(a,b):
    n=max(1,math.ceil(math.dist(a,b)/63))
    return [(round(a[0]+(b[0]-a[0])*i/n),round(a[1]+(b[1]-a[1])*i/n)) for i in range(1,n+1)]


def segment_visible(a,b,monitors):
    # Check integer pixel traversal; dense sampling is cheap for desktop sizes.
    n=max(1,math.ceil(max(abs(a[i]-b[i]) for i in (0,1))))
    return all(visible(tuple(round(a[j]+(b[j]-a[j])*i/n) for j in (0,1)),monitors) for i in range(n+1))


def drag_path(a,b,monitors):
    if not visible(a,monitors) or not visible(b,monitors):raise InputError('Drag endpoints outside real displays')
    if segment_visible(a,b,monitors):return steps(a,b)
    ma=next(m for m in monitors if in_rect(a,m['monitor_rect']));mb=next(m for m in monitors if in_rect(b,m['monitor_rect']))
    edge=shared_edge(ma,mb)
    if edge:
        axis,coordinate,direction,lo,hi=edge
        cross=1-axis
        # Stay inside the common work area if possible.
        lo=max(lo,ma['work'][cross],mb['work'][cross]);hi=min(hi,ma['work'][cross+2],mb['work'][cross+2])
        if hi>lo+4:
            p=[0,0];q=[0,0];p[cross]=q[cross]=(lo+hi)//2
            p[axis]=coordinate-1 if direction<0 else coordinate
            q[axis]=coordinate if direction<0 else coordinate-1
            p,q=tuple(p),tuple(q)
            if all(segment_visible(x,y,monitors) for x,y in ((a,p),(p,q),(q,b))):return steps(a,p)+steps(p,q)+steps(q,b)
    raise InputError('No visible drag route')


def caption_candidates(state,xy,monitors):
    l,t,r,b=state['outer'];cl,ct,cr,cb=state['content'];dx,dy=xy[0]-l,xy[1]-t
    # Central caption, away from system menu and close/min/max controls.
    if ct-t<10:raise InputError('No measurable caption band')
    out=[]
    for f in (.50,.60,.40,.70,.30,.55,.45):
        for g in (.60,.45,.75):
            p=(round(l+(r-l)*f),round(t+(ct-t)*g));q=(p[0]+dx,p[1]+dy)
            if not any(in_rect(q,m['work']) and min(q[0]-m['work'][0],m['work'][2]-1-q[0],q[1]-m['work'][1],m['work'][3]-1-q[1])>=8 for m in monitors):continue
            if visible(p,monitors):
                try:path=drag_path(p,q,monitors)
                except InputError:continue
                out.append((p,q,path))
    return out


class WinInput:
    def __init__(self):
        if sys.platform!='win32':raise InputError('Win32 input requires Windows')
        from ctypes import wintypes as w
        self.w=w;self.u=c.WinDLL('user32',use_last_error=True)
        self.Mouse,self.Input=input_types(c.sizeof(c.c_void_p))
        self.ENUM=c.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,c.POINTER(w.RECT),w.LPARAM)
        class Info(c.Structure):
            _fields_=[('cbSize',w.DWORD),('rcMonitor',w.RECT),('rcWork',w.RECT),('dwFlags',w.DWORD)]
        self.Info=Info
        for n,args,ret in [
            ('SetThreadDpiAwarenessContext',[c.c_void_p],c.c_void_p),('GetThreadDpiAwarenessContext',[],c.c_void_p),('GetWindowDpiAwarenessContext',[w.HWND],c.c_void_p),('AreDpiAwarenessContextsEqual',[c.c_void_p,c.c_void_p],w.BOOL),
            ('IsWindow',[w.HWND],w.BOOL),('IsIconic',[w.HWND],w.BOOL),('IsZoomed',[w.HWND],w.BOOL),('IsWindowVisible',[w.HWND],w.BOOL),
            ('GetWindowThreadProcessId',[w.HWND,c.POINTER(w.DWORD)],w.DWORD),('GetForegroundWindow',[],w.HWND),('SetForegroundWindow',[w.HWND],w.BOOL),('GetAncestor',[w.HWND,w.UINT],w.HWND),
            ('WindowFromPhysicalPoint',[w.POINT],w.HWND),('GetPhysicalCursorPos',[c.POINTER(w.POINT)],w.BOOL),('GetAsyncKeyState',[c.c_int],c.c_short),
            ('GetWindowRect',[w.HWND,c.POINTER(w.RECT)],w.BOOL),('PhysicalToLogicalPointForPerMonitorDPI',[w.HWND,c.POINTER(w.POINT)],w.BOOL),
            ('SendMessageTimeoutW',[w.HWND,w.UINT,w.WPARAM,w.LPARAM,w.UINT,w.UINT,c.POINTER(c.c_size_t)],c.c_ssize_t),
            ('SendInput',[w.UINT,c.POINTER(self.Input),c.c_int],w.UINT),('GetSystemMetrics',[c.c_int],c.c_int),
            ('EnumDisplayMonitors',[w.HDC,c.POINTER(w.RECT),self.ENUM,w.LPARAM],w.BOOL),('GetMonitorInfoW',[w.HANDLE,c.POINTER(Info)],w.BOOL)]:
            f=getattr(self.u,n);f.argtypes=args;f.restype=ret
    @contextmanager
    def physical(self):
        original=self.u.GetThreadDpiAwarenessContext();old=self.u.SetThreadDpiAwarenessContext(-4) or self.u.SetThreadDpiAwarenessContext(-3)
        if not old:raise InputError('Cannot enter physical DPI context')
        try:yield
        finally:
            if not (self.u.SetThreadDpiAwarenessContext(old) or self.u.SetThreadDpiAwarenessContext(old)) or not self.u.AreDpiAwarenessContextsEqual(original,self.u.GetThreadDpiAwarenessContext()):raise AutomationAbort('Input helper DPI context restore failed')
    def valid(self,h,pid):
        p=self.w.DWORD();return bool(self.u.IsWindow(h) and self.u.GetWindowThreadProcessId(h,c.byref(p)) and p.value==pid and self.u.IsWindowVisible(h))
    def restored(self,h):return not (self.u.IsIconic(h) or self.u.IsZoomed(h))
    def foreground(self,h):return self.u.GetForegroundWindow()==h
    def activate(self,h):self.u.SetForegroundWindow(h)
    def cursor(self):
        p=self.w.POINT()
        if not self.u.GetPhysicalCursorPos(c.byref(p)):raise InputError('GetPhysicalCursorPos failed')
        return p.x,p.y
    def down(self,key=1):return bool(self.u.GetAsyncKeyState(key)&0x8000)
    def other_input(self):return any(self.down(k) for k in (2,4,5,6,0x10,0x11,0x12,0x5b,0x5c))
    def busy_input(self):return self.down() or self.other_input()
    def virtual_metrics(self):
        x,y,w,h=(self.u.GetSystemMetrics(k) for k in (76,77,78,79));return x,y,x+w,y+h
    def swapped(self):return bool(self.u.GetSystemMetrics(23))
    def rect(self,h):
        r=self.w.RECT()
        if not self.u.GetWindowRect(h,c.byref(r)):raise InputError('GetWindowRect failed')
        return r.left,r.top,r.right,r.bottom
    def monitors(self):
        out=[];handles=[]
        @self.ENUM
        def callback(h,dc,r,data):handles.append(h);return True
        if not self.u.EnumDisplayMonitors(None,None,callback,0):raise InputError('EnumDisplayMonitors failed')
        for h in handles:
            v=self.Info();v.cbSize=c.sizeof(v)
            if not self.u.GetMonitorInfoW(h,c.byref(v)):raise InputError('GetMonitorInfo failed')
            tr=lambda r:(r.left,r.top,r.right,r.bottom)
            out.append(dict(monitor=int(h),monitor_rect=tr(v.rcMonitor),work=tr(v.rcWork),primary=bool(v.dwFlags&1)))
        return out
    def caption(self,h,point,timeout):
        hit=self.u.WindowFromPhysicalPoint(self.w.POINT(*point))
        if not hit or self.u.GetAncestor(hit,2)!=h:return False
        # Use the target's coordinate context when explicit per-window conversion
        # succeeds, otherwise the documented caller physical screen coordinates.
        # In both paths the actual physical hit must belong to this wrapper.
        lp=self.w.POINT(*point);old=None;context=self.u.GetThreadDpiAwarenessContext()
        converted=bool(self.u.PhysicalToLogicalPointForPerMonitorDPI(h,c.byref(lp)))
        method='physical'
        if converted and (lp.x,lp.y)!=tuple(point):
            target=self.u.GetWindowDpiAwarenessContext(h)
            if not target:return False
            old=self.u.SetThreadDpiAwarenessContext(target)
            if not old:return False
            method='window_logical';coords=(lp.x,lp.y)
        else:coords=point
        try:
            if any(not -32768<=v<=32767 for v in coords):return False
            packed=(coords[0]&0xffff)|((coords[1]&0xffff)<<16);result=c.c_size_t()
            ok=self.u.SendMessageTimeoutW(h,0x84,0,packed,0x23,max(1,int(timeout*1000)),c.byref(result))
            self.last_hit_test={'method':method,'point':tuple(coords),'result':int(result.value) if ok else None}
            return bool(ok and result.value==2)
        finally:
            if old and (not (self.u.SetThreadDpiAwarenessContext(old) or self.u.SetThreadDpiAwarenessContext(old)) or not self.u.AreDpiAwarenessContextsEqual(context,self.u.GetThreadDpiAwarenessContext())):
                raise AutomationAbort('Caption DPI context restore failed')
    def send(self,flags,point=None,desktop=None):
        dx,dy=normalized(point,desktop) if point is not None else (0,0)
        inp=self.Input();inp.type=0;inp.mi=self.Mouse(dx,dy,0,flags,0,0)
        c.set_last_error(0)
        if self.u.SendInput(1,c.byref(inp),c.sizeof(inp))!=1:raise InputError('SendInput failed: Win32 '+str(c.get_last_error()))
    def move(self,p,desktop):self.send(0x8000|0x4000|1,p,desktop)
    def press(self):self.send(2)
    def release(self):self.send(4)


def release_owned(api,ownership,sleep=time.sleep):
    """Only release an outstanding test-owned (or interrupted intent) press."""
    if not ownership.value:return True
    for _ in range(3):
        try:
            # Intent is recorded before DOWN. If the helper died during the
            # call, a queued DOWN may not yet be visible to GetAsyncKeyState.
            # Send UP for both confirmed ownership and interrupted intent.
            api.release()
            sleep(.03)
            if not api.down():ownership.value=0;return True
        except InputError:pass
    return False


def perform_drag(req,api,ownership,cancel,clock=time.monotonic,sleep=time.sleep):
    report={'status':'fail','checks':[],'cleanup':{}};h=req['hwnd'];pid=req['pid'];deadline=req['deadline'];monitors=req['monitors'];desktop=bounds(monitors)
    original=None;last=None;interrupted=False
    def guard(cursor=True,pressed=False):
        if cancel.is_set():raise AutomationAbort('Cancelled input automation')
        if clock()>=deadline:raise InputError('Drag deadline exceeded')
        if not api.valid(h,pid):raise AutomationAbort('Test HWND/PID disappeared')
        if not api.foreground(h):raise AutomationAbort('Foreground changed; refusing mouse input')
        if monitor_signature(api.monitors())!=monitor_signature(monitors):raise AutomationAbort('Monitor configuration changed')
        if cursor and last is not None and not near(api.cursor(),last):raise AutomationAbort('Unexpected cursor movement')
        if pressed and not api.down():raise AutomationAbort('Mouse button released externally')
        if pressed and api.other_input():raise AutomationAbort('Other mouse button or modifier pressed during drag')
        if not pressed and api.busy_input():raise AutomationAbort('Mouse or modifier already pressed')
    try:
        if ownership.value:raise AutomationAbort('Unreleased prior input ownership')
        if not api.valid(h,pid) or not api.restored(h):raise InputError('Invalid or non-restored target window')
        if monitor_signature(api.monitors())!=monitor_signature(monitors):raise AutomationAbort('Monitor configuration changed')
        report['virtual_desktop']=desktop
        if hasattr(api,'virtual_metrics'):report['virtual_screen_metrics']=api.virtual_metrics()
        if api.swapped():raise InputError('Swapped mouse buttons: safe drag not supported')
        if api.busy_input():raise AutomationAbort('Mouse or modifier already pressed')
        if not api.foreground(h):api.activate(h);sleep(.05)
        guard(False)
        if not near(api.rect(h),req['state']['outer'],4):raise InputError('Parent geometry changed before drag')
        original=api.cursor();last=original;chosen=None
        for p,q,path in caption_candidates(req['state'],req['position'],monitors):
            guard()
            if clock()+len(path)*.02+.25>=deadline:continue
            if not api.caption(h,p,min(.25,max(.001,deadline-clock()))):continue
            guard();api.move(p,desktop);sleep(.02);last=p
            actual=api.cursor()
            if not near(actual,p):raise AutomationAbort('Cursor placement mismatch')
            last=actual;guard()
            if api.caption(h,actual,min(.25,max(.001,deadline-clock()))):chosen=(actual,q,drag_path(actual,q,monitors));break
        if chosen is None:raise InputError('No safe verified HTCAPTION point/path')
        p,q,path=chosen;report['checks'].append(dict(caption=p,destination=q,steps=len(path),hwnd=h,pid=pid,hit_test=getattr(api,'last_hit_test',None)))
        guard();ownership.value=1
        try:api.press()
        except InputError:
            # SendInput returned zero for this single-event request. No DOWN
            # was inserted; distinguish this from an interrupted call.
            ownership.value=0;raise
        ownership.value=2;sleep(.1)
        for point in path:
            guard(pressed=True);api.move(point,desktop);sleep(.02)
            if not near(api.cursor(),point):raise AutomationAbort('Unexpected cursor position during drag')
            last=api.cursor()
        sleep(.1);guard(pressed=True)
        if not release_owned(api,ownership,sleep):raise AutomationAbort('Mouse release could not be verified')
        report['status']='pass'
    except AutomationAbort as exc:
        interrupted=True;report.update(status='aborted',error=str(exc))
    except (InputError,OSError,ValueError) as exc:report['error']=str(exc)
    finally:
        released=release_owned(api,ownership,sleep);report['cleanup']['released']=released
        if not released:report.update(status='aborted',error='Mouse release could not be verified')
        if released and not interrupted and original is not None and last is not None and not cancel.is_set() and api.foreground(h) and monitor_signature(api.monitors())==monitor_signature(monitors) and near(api.cursor(),last) and not api.busy_input():
            try:api.move(original,desktop);sleep(.02);report['cleanup']['cursor_restored']=near(api.cursor(),original)
            except InputError:report['cleanup']['cursor_restored']=False
        else:report['cleanup']['cursor_restored']=None
    return report


def helper_entry(req,ownership,cancel,connection):
    try:
        api=WinInput()
        with api.physical():result=perform_drag(req,api,ownership,cancel)
    except BaseException as exc:result={'status':'aborted','error':str(exc)}
    try:connection.send(result)
    finally:connection.close()
