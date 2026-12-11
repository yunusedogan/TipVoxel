"""Shared, one-time popup placement. No process-wide DPI or Tk scaling changes."""
from __future__ import annotations
import sys
import math
import time
from contextlib import contextmanager
import tkinter as tk
from tkinter import ttk


def placement(work, parent, preferred, minimum, frame=(0, 0), margin=12):
    """All arguments in one coordinate space. Return outer rect and client minimum.

    Work and parent are (left, top, right, bottom); sizes are (width, height).
    """
    l,t,r,b = map(int,work)
    fw,fh = (max(0,int(v)) for v in frame)
    if r <= l or b <= t or fw >= r-l or fh >= b-t:
        raise ValueError('Invalid work area or frame exceeds it')
    mx = min(max(0,int(margin)), max(0,(r-l-fw-1)//2))
    my = min(max(0,int(margin)), max(0,(b-t-fh-1)//2))
    aw,ah = max(1,r-l-2*mx-fw),max(1,b-t-2*my-fh)
    cw,ch = (max(1,min(a,max(int(p),int(m)))) for a,p,m in zip((aw,ah),preferred,minimum))
    mw,mh = (min(c,max(1,int(m))) for c,m in zip((cw,ch),minimum))
    w,h = cw+fw,ch+fh
    x = max(l+mx,min((parent[0]+parent[2]-w)//2,r-mx-w))
    y = max(t+my,min((parent[1]+parent[3]-h)//2,b-my-h))
    return (x,y,w,h),(mw,mh)


class _CoordinateConversionError(OSError):
    def __init__(self, function, winerror):
        self.function, self.winerror = function, winerror
        super().__init__(f"{function} failed (Win32 error {winerror})")


class _DpiRestoreError(RuntimeError):
    """A failed restoration must not be treated as an ordinary geometry fallback."""



@contextmanager
def _physical_context(set_context):
    """Scope only native calls; never create widgets or pump Tk here.

    PMv2 is preferred; PMv1 also provides physical screen coordinates.
    The original opaque context (not a guessed awareness enum) is restored.
    """
    old = set_context(-4) or set_context(-3)
    if not old:
        raise OSError('Could not enter a per-monitor DPI context')
    try:
        yield
    finally:
        if not set_context(old) and not set_context(old):
            raise _DpiRestoreError('Could not restore original thread DPI context')


class _Windows:
    """Native screen rectangles use physical pixels in a scoped DPI context.

    Tk's toplevel HWND is the content child of a native WM wrapper. Measure
    both using GetWindowRect under the same context, not GetClientRect's
    window-local coordinates divided by Tk's potentially virtualized pixels.
    """
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w
        self.c, self.w = c, w
        self.u = c.WinDLL('user32', use_last_error=True)
        class MONITORINFO(c.Structure):
            _fields_ = [('cbSize',w.DWORD),('rcMonitor',w.RECT),('rcWork',w.RECT),('dwFlags',w.DWORD)]
        self.INFO = MONITORINFO
        self.ENUMPROC = c.WINFUNCTYPE(w.BOOL,w.HANDLE,w.HDC,c.POINTER(w.RECT),w.LPARAM)
        for name,args,ret in [
            ('GetAncestor',[w.HWND,w.UINT],w.HWND),
            ('MonitorFromWindow',[w.HWND,w.DWORD],w.HANDLE),
            ('GetMonitorInfoW',[w.HANDLE,c.POINTER(MONITORINFO)],w.BOOL),
            ('GetWindowRect',[w.HWND,c.POINTER(w.RECT)],w.BOOL),
            ('GetClientRect',[w.HWND,c.POINTER(w.RECT)],w.BOOL),
            ('SetWindowPos',[w.HWND,w.HWND,c.c_int,c.c_int,c.c_int,c.c_int,w.UINT],w.BOOL),
            ('SetThreadDpiAwarenessContext',[c.c_void_p],c.c_void_p),
            ('GetThreadDpiAwarenessContext',[],c.c_void_p),
            ('GetWindowDpiAwarenessContext',[w.HWND],c.c_void_p),
            ('AreDpiAwarenessContextsEqual',[c.c_void_p,c.c_void_p],w.BOOL),
            ('GetAwarenessFromDpiAwarenessContext',[c.c_void_p],c.c_int),
            ('GetDpiForWindow',[w.HWND],w.UINT),
            ('PhysicalToLogicalPointForPerMonitorDPI',[w.HWND,c.POINTER(w.POINT)],w.BOOL),
            ('LogicalToPhysicalPointForPerMonitorDPI',[w.HWND,c.POINTER(w.POINT)],w.BOOL),
            ('EnumDisplayMonitors',[w.HDC,c.POINTER(w.RECT),self.ENUMPROC,w.LPARAM],w.BOOL),
        ]:
            f=getattr(self.u,name);f.argtypes=args;f.restype=ret

    def _context(self):
        return _physical_context(self.u.SetThreadDpiAwarenessContext)

    @staticmethod
    def _tuple(r):
        return r.left,r.top,r.right,r.bottom

    def _rect(self,hwnd,client=False):
        r=self.w.RECT()
        fn=self.u.GetClientRect if client else self.u.GetWindowRect
        if not fn(hwnd,self.c.byref(r)):
            raise OSError('Could not read window rectangle')
        return self._tuple(r)

    def _monitor_info(self,mon):
        info=self.INFO();info.cbSize=self.c.sizeof(info)
        if not mon or not self.u.GetMonitorInfoW(mon,self.c.byref(info)):
            raise OSError('Could not read monitor work area')
        return {'monitor':int(mon),'monitor_rect':self._tuple(info.rcMonitor),
                'work':self._tuple(info.rcWork),'primary':bool(info.dwFlags & 1)}

    def _root_handle(self,raw):
        hwnd=self.u.GetAncestor(raw,2)  # GA_ROOT, not GA_ROOTOWNER
        if not hwnd:raise OSError('Could not resolve native WM wrapper')
        return hwnd

    def state(self,window):
        # Read Tk state outside the temporary native DPI context.
        raw=window.winfo_id();tw,th=window.winfo_width(),window.winfo_height()
        original_context=self.u.GetThreadDpiAwarenessContext()
        if not original_context:raise OSError('Could not read current thread DPI context')
        # In the original Tk context GetWindowRect is allowed to be virtualized.
        # This gives a synchronous logical content size even if a Configure event
        # has not yet updated winfo_width/height. Never use it for placement.
        logical_content=self._rect(raw)
        with self._context():
            hwnd=self._root_handle(raw)
            mon=self._monitor_info(self.u.MonitorFromWindow(hwnd,2))
            outer=self._rect(hwnd)
            if raw==hwnd:
                raise OSError('Tk content child and WM wrapper are not distinct')
            content=self._rect(raw)
            local_client=self._rect(hwnd,client=True)  # diagnostic only
            window_context=self.u.GetWindowDpiAwarenessContext(hwnd)
            awareness=self.u.GetAwarenessFromDpiAwarenessContext(window_context)
            dpi=self.u.GetDpiForWindow(hwnd)
            if not window_context or not dpi or awareness not in (0,1,2):
                raise OSError('Could not read window DPI awareness')
        restored=self.u.GetThreadDpiAwarenessContext()
        if not self.u.AreDpiAwarenessContextsEqual(original_context,restored):
            raise _DpiRestoreError('Thread DPI context differs after native measurement')
        thread_awareness=self.u.GetAwarenessFromDpiAwarenessContext(restored)
        logical_matches_context=bool(self.u.AreDpiAwarenessContextsEqual(original_context,window_context))
        logical_outer=self._rect(hwnd)
        return dict(mon, hwnd=int(hwnd), child_hwnd=int(raw), outer=outer, content=content,
                    native_local_client=local_client, tk_size=(tw,th),
                    logical_content=logical_content,logical_outer=logical_outer,logical_matches_context=logical_matches_context,
                    window_awareness=awareness,window_dpi=dpi,thread_awareness=thread_awareness,
                    thread_context=int(restored),window_context=int(window_context))

    def move(self,hwnd,rect):
        # Signed physical desktop coordinates, no z-order/owner/activation changes.
        with self._context():
            if not self.u.SetWindowPos(hwnd,None,*map(int,rect),0x0214):
                raise OSError('Could not position window')

    def move_position(self,hwnd,x,y):
        # Test setup only: move without resizing the physical wrapper.
        with self._context():
            if not self.u.SetWindowPos(hwnd,None,int(x),int(y),0,0,0x0215):
                raise OSError('Could not move window without resizing')

    def convert(self,hwnd,point,to_logical=True):
        # These APIs explicitly use the supplied window's awareness, independent
        # of the caller's awareness. Do not multiply a global desktop origin.
        p=self.w.POINT(*map(int,point))
        name=('PhysicalToLogicalPointForPerMonitorDPI' if to_logical else
              'LogicalToPhysicalPointForPerMonitorDPI')
        fn=getattr(self.u,name)
        self.c.set_last_error(0)
        if not fn(hwnd,self.c.byref(p)):
            raise _CoordinateConversionError(name,self.c.get_last_error() or None)
        return p.x,p.y

    def monitors(self):
        result=[];handles=[]
        @self.ENUMPROC
        def callback(mon,dc,rect,data):
            handles.append(mon);return True
        with self._context():
            if not self.u.EnumDisplayMonitors(None,None,callback,0):
                raise OSError('Could not enumerate display monitors')
            result=[self._monitor_info(mon) for mon in handles]
        return result


def native_window_state(window):
    """Opt-in diagnostic: snapshot the current native physical bounds on Windows."""
    if sys.platform!='win32':raise OSError('Native Windows diagnostics require Windows')
    window.update_idletasks()
    return _Windows().state(window)


def _size(rect):return rect[2]-rect[0],rect[3]-rect[1]


def _contains(work,rect):
    return (work[0]<=rect[0]<rect[2]<=work[2] and
            work[1]<=rect[1]<rect[3]<=work[3])


def _intersection_area(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))


def _parent_target(state,monitors):
    """Use physical intersection for spanning parents; native choice for ties/off-screen."""
    areas=[(m,_intersection_area(state['outer'],m['monitor_rect'])) for m in monitors]
    result=dict(state,native_monitor=state['monitor'],
                physical_intersections=[dict(monitor=m['monitor'],area=a) for m,a in areas],
                selection_method='native')
    positive=[(m,a) for m,a in areas if a>0]
    if len(positive)>1:
        largest=max(a for m,a in positive)
        winners=[m for m,a in positive if a==largest]
        if len(winners)==1:
            result.update(winners[0]);result['selection_method']='physical_intersection'
    return result


def _scale_and_frame(state):
    cw,ch=_size(state['content']);ow,oh=_size(state['outer']);tw,th=state['tk_size']
    if min(cw,ch,tw,th)<=0 or not _contains(state['outer'],state['content']):
        raise OSError('Invalid native content measurement')
    # Prefer a same-context native logical size when Tk is still processing
    # a cross-monitor Configure notification. At a settled layout these agree.
    if state.get('logical_matches_context') and state.get('logical_content'):
        lw,lh=_size(state['logical_content'])
        if min(lw,lh)>0:
            tw,th=lw,lh
    sx,sy=cw/tw,ch/th
    if not all(math.isfinite(v) and .1<=v<=10 for v in (sx,sy)):
        raise OSError('Invalid native/Tk scale')
    return (sx,sy),(ow-cw,oh-ch)


def _target_geometry(state,parent,preferred,minimum):
    (sx,sy),frame=_scale_and_frame(state)
    p=tuple(round(v*s) for v,s in zip(preferred,(sx,sy)))
    m=tuple(round(v*s) for v,s in zip(minimum,(sx,sy)))
    rect,mins=placement(parent['work'],parent['outer'],p,m,frame,round(12*max(sx,sy)))
    # Floor to ensure a Tk minimum cannot exceed the available physical size.
    tk_min=tuple(max(1,math.floor(v/s)) for v,s in zip(mins,(sx,sy)))
    return rect,tk_min,(sx,sy),frame


def _same_target(state,parent):
    return state['monitor']==parent['monitor'] and _contains(parent['work'],state['outer'])


def _near_rect(actual,requested,scale):
    x,y,w,h=requested
    tolerance=max(3,math.ceil(2*max(scale)))
    return all(abs(a-b)<=tolerance for a,b in zip(actual,(x,y,x+w,y+h)))


def _absolute_geometry(size,position):
    # Tk 8.6 Windows ParseGeometry accepts a sign separator followed by a
    # signed integer. A literal '+' prevents right/bottom anchoring.
    return f'{int(size[0])}x{int(size[1])}+{int(position[0])}+{int(position[1])}'


def _measured_logical(window,api,state,rect,scale,target):
    """Two agreeing snapshots in the original, window-matching DPI context.

    This is not a fallback for contradictory successful conversions.
    """
    def validate(st):
        if not _same_target(st,target) or not _near_rect(st['outer'],rect,scale):
            raise OSError('Measured logical synchronization: physical target mismatch')
        if not st.get('logical_matches_context') or st.get('thread_awareness')!=st.get('window_awareness'):
            raise OSError('Measured logical synchronization: DPI context mismatch')
        lo,lc=st.get('logical_outer'),st.get('logical_content')
        if not lo or not lc or not _contains(lo,lc):
            raise OSError('Measured logical synchronization: invalid logical bounds')
        size=_size(lc)
        if min(size)<=0 or max(abs(a-b) for a,b in zip(size,st['tk_size']))>2:
            raise OSError('Measured logical synchronization: logical/Tk size mismatch')
        observed,_=_scale_and_frame(st)
        if any(abs(a-b)>max(.03, .02*b) for a,b in zip(observed,scale)):
            raise OSError('Measured logical synchronization: inconsistent scale')
        # Validate the outer and each frame inset using the independently
        # measured content ratio. Rounding at high DPI can cost a few pixels.
        for a,b,k in zip(_size(st['outer']),_size(lo),observed):
            if abs(a-b*k)>max(4,math.ceil(3*k)):
                raise OSError('Measured logical synchronization: inconsistent frame')
        return lo[:2],size
    point,size=validate(state)
    window.update_idletasks();again=api.state(window)
    validate(again)
    for k in ('hwnd','child_hwnd','monitor','window_context','thread_context'):
        if state.get(k) is None or state.get(k)!=again.get(k):
            raise OSError('Measured logical synchronization: changed handle/context/monitor')
    for k in ('outer','content','logical_outer','logical_content','tk_size'):
        if max(abs(a-b) for a,b in zip(state[k],again[k]))>2:
            raise OSError('Measured logical synchronization: unstable measurement')
    point,size=validate(again)
    return point,size,again


def _sync_geometry(window,api,state,rect,scale,frame,target=None,diagnostic=None):
    """Reassert the desired client size AND absolute WM location in Tk.

    A native move alone can leave a deferred Tk geometry request stale.
    Convert the outer origin with the target HWND; compare the conversion
    with synchronous native logical bounds in the original Tk context.
    """
    hwnd=state['hwnd']
    try:
        point=api.convert(hwnd,rect[:2]);back=api.convert(hwnd,point,False)
    except _CoordinateConversionError as exc:
        error={'function':exc.function,'winerror':exc.winerror}
        if diagnostic is not None:diagnostic['conversion_error']=error
        if target is None:target=state
        point,size,verified=_measured_logical(window,api,state,rect,scale,target)
        geometry=_absolute_geometry(size,point)
        window.geometry(geometry);window.update_idletasks()
        return dict(geometry=geometry,logical_origin=point,roundtrip=None,client=size,
                    synchronization_method='measured_logical',conversion_error=error,
                    logical_measurement_verified=True,second_measurement=verified)
    if max(abs(a-b) for a,b in zip(back,rect[:2]))>max(3,math.ceil(2*max(scale))):
        raise OSError('Physical/logical coordinate round trip disagrees')
    size=tuple(max(1,math.floor((v-f)/k+1e-8)) for v,f,k in zip(rect[2:],frame,scale))
    if _same_target(state,{'monitor':state['monitor'],'work':state['work']}) and _near_rect(state['outer'],rect,scale):
        # The full-size native move has a more accurate pixel ratio than the
        # small seed. Preserve the measured client dimensions if it fits.
        size=_size(state['logical_content']) if state.get('logical_matches_context') and state.get('logical_content') else state['tk_size']
    logical_outer=state.get('logical_outer')
    if state.get('logical_matches_context') and logical_outer and _near_rect(state['outer'],rect,scale):
        # Compare against synchronous logical outer geometry in the Tk context.
        if max(abs(a-b) for a,b in zip(point,logical_outer[:2]))>4:
            raise OSError('Converted origin differs from synchronous logical outer bounds')
    geometry=_absolute_geometry(size,point)
    window.geometry(geometry);window.update_idletasks()
    return {'geometry':geometry,'logical_origin':point,'roundtrip':back,'client':size,'synchronization_method':'converted'}


class _PopupLifecycle:
    """One bounded startup transaction, no permanent Configure handler.

    Native calls are scoped; Tk/event-loop operations are never executed under
    a temporary DPI context. The mapped window stays transparent until stable.
    """
    def __init__(self,window,parent,preferred,minimum,api,report,activate=None,abort=None):
        self.window,self.parent,self.api,self.report=window,parent,api,report
        self.preferred,self.minimum=preferred,minimum
        self.activate,self.abort=tuple(activate or ()),abort
        self.active=True;self.pending=None;self.bindings=[];self.revealed=False
        self.input_tag=None;self.input_widgets=[];self.input_commands=[]
        self.activated=False;self.activation_count=0;self.stable=0;self.started=time.monotonic()
        self.original_alpha=window.attributes('-alpha');self.target=None;self.last_target=None
        self.requested=None;self.scale=None;self.previous=None;self.reveal_time=None;self.activation_time=None;self.synced=None;self.logical_retry_used=False
        self.report.update(status='native_pending',timeline=[])

    def _record(self,stage,state=None,**extra):
        entry=dict(stage=stage,elapsed_ms=round((time.monotonic()-self.started)*1000,3),**extra)
        if state is not None:entry['state']=state
        self.report['timeline'].append(entry)
        return state

    def _measure(self,stage):
        state=self.api.state(self.window)
        owners={}
        for label,method in [('grab_owner','grab_current'),('focus_owner','focus_get')]:
            try:
                owner=getattr(self.window,method)();owners[label]=str(owner) if owner is not None else None
            except (AttributeError,tk.TclError,KeyError):owners[label]=None
        return self._record(stage,state,tk_geometry=self.window.geometry(),**owners)

    def _bind(self,event,callback):
        token=self.window.bind(event,callback,add='+');self.bindings.append((event,token))

    def _install_input_guard(self):
        w=self.window
        # Tk 3.9/3.10 unbind semantics can erase unrelated scripts. A unique
        # bindtag also blocks input before widget/class bindings while hidden.
        if not hasattr(w,'bindtags'):
            self._bind('<Destroy>',self._destroyed);self._bind('<ButtonPress>',self._interaction);self._bind('<KeyPress>',self._interaction);return
        tag='TipVoxelStartup'+str(id(self));self.input_tag=tag
        def attach(widget):
            tags=widget.bindtags();widget.bindtags((tag,)+tags);self.input_widgets.append(widget)
            for child in widget.winfo_children():attach(child)
        attach(w)
        for event,action in [('<Destroy>',self._destroyed)]+[(e,self._interaction) for e in ('<ButtonPress>','<ButtonRelease>','<KeyPress>','<KeyRelease>')]:
            command=w.bind_class(tag,event,action);self.input_commands.append((event,command))

    def _cleanup(self):
        self.active=False
        if self.pending is not None:
            try:self.window.after_cancel(self.pending)
            except tk.TclError:pass
            self.pending=None
        for event,token in self.bindings:
            try:self.window.unbind(event,token)
            except tk.TclError:pass
        self.bindings.clear()
        if self.input_tag:
            for widget in self.input_widgets:
                try:widget.bindtags(tuple(t for t in widget.bindtags() if t!=self.input_tag))
                except tk.TclError:pass
            for event,command in self.input_commands:
                try:
                    self.window.unbind_class(self.input_tag,event)
                    if command:self.window._root().deletecommand(command)
                except (tk.TclError,ValueError):pass
            self.input_tag=None;self.input_widgets.clear();self.input_commands.clear()

    def _destroyed(self,event):
        if event.widget is self.window and self.active:
            self.report['status']='native_cancelled';self._cleanup()

    def _interaction(self,event):
        # Once exposed, a real client input takes ownership. Never move a
        # window in response to later user input; do not certify early.
        if self.active:
            if not self.revealed:return 'break'
            self.report['status']='native_user_interrupted';self._cleanup()

    def _correct(self,state):
        if len(self.report['attempts'])>=4:raise OSError('Four native placement attempts exhausted')
        # If a delayed event undid an otherwise valid native move, first
        # reapply the already converted Tk geometry in its own context. This
        # avoids generating another cross-awareness native resize message.
        if self.synced is not None and not self.logical_retry_used:
            self.logical_retry_used=True
            self.window.geometry(self.synced['geometry']);self.window.update_idletasks()
            state=self._measure('after_logical_retry')
            self.report['attempts'].append(dict(attempt=len(self.report['attempts'])+1,
                method='tk_retry',requested=self.requested,scale=self.scale,
                synchronization=self.synced,actual=state))
            self.stable=0;self.previous=None
            return state
        if state['monitor']==self.target['monitor']:self.last_target=state
        rect,mins,scale,frame=_target_geometry(self.last_target,self.target,self.preferred,self.minimum)
        self.requested,self.scale=rect,scale
        self.synced=None
        w=self.window;w.minsize(*mins);w.update_idletasks()
        self.api.move(state['hwnd'],rect);w.update_idletasks()
        state=self._measure('after_native_move')
        entry=dict(attempt=len(self.report['attempts'])+1,method='native_and_tk',requested=rect,tk_minimum=mins,scale=scale,frame=frame,actual=state)
        self.report['attempts'].append(entry)
        if state['monitor']==self.target['monitor']:
            entry['synchronization']=_sync_geometry(w,self.api,state,rect,scale,frame,self.target,entry)
            self.synced=entry['synchronization']
            state=self._measure('after_tk_synchronization');entry['after_sync']=state
        self.stable=0;self.previous=None
        return state

    def start(self):
        w=self.window
        self.target=self.api.state(self.parent)
        if hasattr(self.api,'monitors'):
            self.target=_parent_target(self.target,self.api.monitors())
        self.report['target']=self.target
        self._record('target_selected',self.target)
        self._install_input_guard()
        w.attributes('-alpha',0.0);w.minsize(1,1);w.geometry('320x240')
        w.deiconify();w.update_idletasks()
        initial=self._measure('before_native_placement');self.report['initial']=initial
        l,t,r,b=self.target['work'];width,height=min(360,r-l),min(280,b-t)
        seed=(l+(r-l-width)//2,t+(b-t-height)//2,width,height)
        self.api.move(initial['hwnd'],seed);w.update_idletasks()
        state=self._measure('after_seed');self.report['seed']=dict(requested=seed,actual=state)
        if state['monitor']!=self.target['monitor']:raise OSError('Seed did not reach parent monitor')
        self.last_target=state
        state=self._correct(state)
        self._activate();self.activation_time=time.monotonic()
        self._schedule(0,'after_idle')
        return state['tk_size']

    def _activate(self):
        if not self.activated:
            self._measure('before_activation')
            # The caller may supply distinct grab and focus steps.
            for name,action in self.activate[self.activation_count:]:
                self._measure('before_'+name)
                action();self.activation_count+=1;self._measure('after_'+name)
            self.activated=True

    def _schedule(self,delay,stage):
        if self.active:
            self.pending=self.window.after(delay,lambda:self._check(stage)) if delay else self.window.after_idle(lambda:self._check(stage))

    def _good(self,state):
        if not (_same_target(state,self.target) and
                _near_rect(state['outer'],self.requested,self.scale) and self.synced is not None):
            return False
        if self.synced.get('synchronization_method')=='measured_logical':
            # Physical stability alone is insufficient for this alternate
            # synchronization: keep checking Tk/logical agreement at reveal.
            if not state.get('logical_matches_context') or not state.get('logical_outer') or not state.get('logical_content'):
                return False
            if not _contains(state['logical_outer'],state['logical_content']):return False
            for observed,expected,tolerance in ((state['logical_outer'][:2],self.synced['logical_origin'],4),
                    (_size(state['logical_content']),self.synced['client'],2),(state['tk_size'],self.synced['client'],2)):
                if max(abs(a-b) for a,b in zip(observed,expected))>tolerance:return False
        return True

    def _check(self,stage):
        self.pending=None
        if not self.active:return
        try:
            state=self._measure(stage)
            if time.monotonic()-self.started>=1.0:
                raise OSError('Native popup did not settle within one second')
            if not self._good(state):
                # Conceal any startup correction. Never re-enter after verified.
                if self.revealed:
                    self.window.attributes('-alpha',0.0);self.revealed=False
                self._correct(state);self._schedule(50,'after_correction');return
            if self.previous is not None and state['monitor']==self.previous['monitor'] and _near_rect(state['outer'],(self.previous['outer'][0],self.previous['outer'][1],*_size(self.previous['outer'])),self.scale):
                self.stable+=1
            else:self.stable=1
            self.previous=state
            if not self.revealed:
                # Explicit 0/50/150/300 ms checks, including after activation.
                delay={'after_idle':50,'after_50ms':100,'after_150ms':150}.get(stage)
                if delay is not None:
                    self._schedule(delay,{'after_idle':'after_50ms','after_50ms':'after_150ms','after_150ms':'after_300ms'}[stage]);return
                if self.stable<2 or time.monotonic()-self.activation_time<.29:
                    self._schedule(50,'settling');return
                self.window.attributes('-alpha',self.original_alpha);self.revealed=True
                self.reveal_time=time.monotonic();self.stable=0;self.previous=None
                self._measure('after_reveal');self._schedule(0,'reveal_idle');return
            if self.stable<2 or time.monotonic()-self.reveal_time<.045:
                self._schedule(50,'reveal_settled');return
            self.report.update(status='native_verified',final=state,preferred_geometry_matched=True)
            self._cleanup()
        except (_DpiRestoreError,OSError,ValueError,AttributeError,tk.TclError) as exc:
            self.fail(exc)

    def fail(self,exc):
        self.report.update(status='native_fatal' if isinstance(exc,_DpiRestoreError) else 'native_fallback',error=str(exc))
        self._cleanup()
        # Never leave an invisible window holding a modal grab.
        w=self.window
        try:
            if isinstance(exc,_DpiRestoreError):
                if self.abort is not None:self.abort()
                else:w.destroy()
                return
            # If a correctly contained native rectangle exists but never met
            # the strict settling criterion, retain it rather than send the
            # user to a different monitor via the generic Tk fallback.
            contained=False
            if self.target is not None:
                try:contained=_same_target(self.api.state(w),self.target)
                except _DpiRestoreError:raise
                except (OSError,AttributeError,ValueError,tk.TclError):pass
            if contained:self.report['fallback_strategy']='retained_contained_native'
            else:
                self.report['fallback_strategy']='portable'
                _fallback(w,self.parent,self.preferred,self.minimum)
                w.deiconify();w.update_idletasks();_fallback(w,self.parent,self.preferred,self.minimum)
            if not self.activated:
                for _,action in (self.activate or ())[self.activation_count:]:
                    action();self.activation_count+=1
                self.activated=True
        except (_DpiRestoreError,OSError,ValueError,AttributeError,tk.TclError) as fallback_error:
            self.report['fallback_error']=str(fallback_error)
            if isinstance(fallback_error,_DpiRestoreError):self.report['status']='native_fatal'
            try:
                if self.abort is not None:self.abort()
                else:w.destroy()
            except tk.TclError:pass
        finally:
            try:w.attributes('-alpha',self.original_alpha)
            except tk.TclError:pass


def _native_place(window,parent,preferred,minimum,api,report,activate=None,abort=None):
    lifecycle=_PopupLifecycle(window,parent,preferred,minimum,api,report,activate,abort)
    window._tipvoxel_lifecycle=lifecycle
    try:return lifecycle.start()
    except (_DpiRestoreError,OSError,ValueError,AttributeError,tk.TclError) as exc:
        lifecycle.fail(exc)
        if isinstance(exc,_DpiRestoreError):raise
        return preferred


def _fallback(window,parent,preferred,minimum):
    # Tk has no portable monitor work-area API. Reserve conservative frame / bar
    # allowances rather than pretend screen size is the usable desktop.
    vx,vy=window.winfo_vrootx(),window.winfo_vrooty()
    sw,sh=window.winfo_vrootwidth(),window.winfo_vrootheight()
    if sw<=1 or sh<=1: vx,vy,sw,sh=0,0,window.winfo_screenwidth(),window.winfo_screenheight()
    work=(vx,vy+min(24,sh//10),vx+sw,vy+sh-min(48,sh//10))
    px,py=parent.winfo_rootx(),parent.winfo_rooty()
    pr=(px,py,px+parent.winfo_width(),py+parent.winfo_height())
    frame=(12,36)
    (x,y,w,h),mins=placement(work,pr,preferred,minimum,frame)
    window.minsize(*mins)
    # Tk's negative offsets mean distance from right/bottom, not signed origins.
    # Most fallback Tk roots start at zero; translate a negative origin if present.
    window.geometry(f'{max(1,w-frame[0])}x{max(1,h-frame[1])}+{max(0,x-vx)}+{max(0,y-vy)}')
    window.update_idletasks()
    return max(1,w-frame[0]),max(1,h-frame[1])


def place_popup(window,parent,preferred,minimum,activate=None,abort=None):
    """Place with a bounded startup lifecycle; never recenter user moves.

    A diagnostic record lives on the popup only. Normal use creates no logs.
    """
    parent=parent.winfo_toplevel();parent.update_idletasks()
    preferred=tuple(map(int,preferred));minimum=tuple(map(int,minimum))
    report={'status':'portable_fallback','preferred':preferred,'minimum':minimum,'attempts':[]}
    window._tipvoxel_placement=report
    if sys.platform=='win32':
        try:
            return _native_place(window,parent,preferred,minimum,_Windows(),report,activate,abort)
        except (OSError,AttributeError,ValueError,tk.TclError) as exc:
            report['status']='native_fallback';report['error']=str(exc)
    # Preserve the existing portable path. It is not proof of native containment.
    _fallback(window,parent,preferred,minimum)
    window.deiconify();window.update_idletasks()
    size=_fallback(window,parent,preferred,minimum)
    for _,action in activate or ():action()
    return size


class ScrollableForm(ttk.Frame):
    """A form that fills its viewport normally, scrolling only when constrained.

    Place action buttons outside this frame to keep them accessible.
    """
    def __init__(self,parent,padding=0):
        super().__init__(parent)
        self.columnconfigure(0,weight=1);self.rowconfigure(0,weight=1)
        self.canvas=tk.Canvas(self,highlightthickness=0,borderwidth=0,width=1,height=1,background=ttk.Style(self).lookup('TFrame','background') or '#f0f0f0')
        self.canvas.grid(row=0,column=0,sticky='nsew')
        self.bar=ttk.Scrollbar(self,orient='vertical',command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.content=ttk.Frame(self.canvas,padding=padding)
        self.item=self.canvas.create_window(0,0,window=self.content,anchor='nw')
        self.canvas.bind('<Configure>',self._resize,add='+')
        for event in ('<MouseWheel>','<Button-4>','<Button-5>'):self.canvas.bind(event,self._wheel,add='+')
        self.content.bind('<Configure>',self._resize,add='+')
        self._scrolling=False
    def prepare(self):
        self.update_idletasks()
        self.canvas.configure(width=self.content.winfo_reqwidth(),height=self.content.winfo_reqheight())
        self._bind_scroll(self.content)
        self.update_idletasks()
    def _resize(self,event=None):
        width,height=self.canvas.winfo_width(),self.canvas.winfo_height()
        if width<=1 or height<=1:return
        need=self.content.winfo_reqheight()
        scrolling=need>height
        if scrolling!=self._scrolling:
            self._scrolling=scrolling
            if scrolling:self.bar.grid(row=0,column=1,sticky='ns')
            else:self.bar.grid_remove();self.canvas.yview_moveto(0)
        self.canvas.itemconfigure(self.item,width=width,height=max(height,need))
        self.canvas.configure(scrollregion=(0,0,width,max(height,need)))
    def _bind_scroll(self,widget):
        if not isinstance(widget,tk.Text):
            for event in ('<MouseWheel>','<Button-4>','<Button-5>'):widget.bind(event,self._wheel,add='+')
        widget.bind('<FocusIn>',lambda e:self._reveal(e.widget),add='+')
        for child in widget.winfo_children():self._bind_scroll(child)
    def _wheel(self,event):
        if not self._scrolling:return
        self.canvas.yview_scroll(-1 if getattr(event,'num',None)==4 or getattr(event,'delta',0)>0 else 1,'units');return 'break'
    def _reveal(self,widget):
        if not self._scrolling:return
        height=self.canvas.winfo_height();total=self.content.winfo_height()
        top=widget.winfo_rooty()-self.content.winfo_rooty();bottom=top+widget.winfo_height()
        visible=self.canvas.canvasy(0)
        if top<visible:self.canvas.yview_moveto(max(0,top)/total)
        elif bottom>visible+height:self.canvas.yview_moveto(max(0,bottom-height)/total)
