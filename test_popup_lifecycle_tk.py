"""Exercise startup callbacks, input tags, and destruction using real Tk.
Native geometry is simulated on this display; not a substitute for Windows.
"""
import time, tkinter as tk
from TipVoxel_Window_Geometry import _native_place

class TkAdapter:
    def __init__(self,root,window):self.root,self.window=root,window;self.moves=0
    def state(self,w):
        x,y=w.winfo_rootx(),w.winfo_rooty();width,height=w.winfo_width(),w.winfo_height()
        rect=(x,y,x+width,y+height)
        return dict(hwnd=2 if w is self.window else 1,monitor=1,work=(0,0,w.winfo_screenwidth(),w.winfo_screenheight()),outer=rect,content=rect,tk_size=(width,height),logical_content=rect,logical_outer=rect,logical_matches_context=True)
    def move(self,hwnd,rect):
        self.moves+=1;x,y,w,h=rect;self.window.geometry(f'{w}x{h}+{x}+{y}')
    def convert(self,hwnd,point,to_logical=True):return point

def pump(root,seconds):
    end=time.monotonic()+seconds
    while time.monotonic()<end:root.update();time.sleep(.005)
    root.update()

def run():
    root=tk.Tk();root.geometry('700x500+60+60');root.update();base=set(root._tclCommands or [])
    try:
        for cancel in (False,True):
            parent=tk.Toplevel(root);parent.geometry('600x400+100+100');root.update()
            win=tk.Toplevel(parent);win.withdraw();button=tk.Button(win,text='Test');button.pack();root.update_idletasks()
            original_tags=button.bindtags();report={'attempts':[]};api=TkAdapter(root,win)
            _native_place(win,parent,(400,300),(200,150),api,report,activate=(('grab',win.grab_set),))
            assert report['status']=='native_pending' and float(win.attributes('-alpha'))==0.0
            assert button.bindtags()!=original_tags and win.grab_current()==win
            if cancel:
                parent.destroy();pump(root,.5)
                assert report['status']=='native_cancelled' and not win._tipvoxel_lifecycle.active
            else:
                pump(root,.5);assert report['status']=='native_verified',report
                assert button.bindtags()==original_tags and float(win.attributes('-alpha'))==1.0
                assert not win._tipvoxel_lifecycle.active and win._tipvoxel_lifecycle.pending is None
                count=api.moves;win.geometry('410x310+20+20');pump(root,.15);assert api.moves==count
                parent.destroy();root.update()
            assert root.grab_current() is None
            assert set(root._tclCommands or [])==base, 'Startup bind-class Tcl commands leaked'
        print('PASS: actual Tk startup timers, input bindtags, modal grab, parent destruction, manual move and Tcl callback cleanup (simulated native geometry).')
    finally:root.destroy()
if __name__=='__main__':run()
