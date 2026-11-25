# -*- coding: utf-8 -*-
"""TipVoxel 1.0 Windows double-click launcher (no terminal when run by pythonw).

Keep this file beside TipVoxel_1_0.py. The GUI/CLI implementation remains
entirely in TipVoxel_1_0.py; the launcher makes no scientific data changes.
"""
from pathlib import Path
import runpy
import sys
import tempfile
import traceback
from datetime import datetime

APP_TITLE = 'TipVoxel 1.0'
PROGRAM = Path(__file__).resolve().parent / 'TipVoxel_1_0.py'


def show_failure(message):
    """Show useful failure feedback even without a working Python Tk install."""
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(f'{APP_TITLE} — Startup Error', message, parent=root)
        root.destroy()
        return
    except Exception:
        pass
    if sys.platform == 'win32':
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message,
                                             f'{APP_TITLE} — Startup Error', 0x10)
            return
        except Exception:
            pass
    try:
        sys.stderr.write(message + '\n')
    except Exception:
        pass


def main():
    try:
        if not PROGRAM.is_file():
            raise FileNotFoundError(
                f'Main program not found: {PROGRAM}\n'
                'Keep Launch_TipVoxel_1_0.pyw and TipVoxel_1_0.py in the same folder.')
        # runpy preserves __file__ for TipVoxel_1_0.py, so auto-detection of
        # the adjacent HDF5 does not depend on the working directory.
        sys.argv = [str(PROGRAM), '--gui']
        runpy.run_path(str(PROGRAM), run_name='__main__')
    except SystemExit as exc:
        if exc.code in (None, 0):
            return
        # The main program's explicit error return is also a launch error.
        show_failure(f'{APP_TITLE} exited with status {exc.code}.\n\n'
                     'Run "py TipVoxel_1_0.py" in PowerShell for details.')
    except BaseException:
        details = traceback.format_exc()
        log_path = None
        try:
            when = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
            log_path = Path(tempfile.gettempdir()) / f'TipVoxel_1_0_startup_error_{when}.txt'
            log_path.write_text(details, encoding='utf-8')
        except Exception:
            pass
        message = (f'{APP_TITLE} could not start.\n\n'
                   f'{details.splitlines()[-1]}\n\n'
                   'Ensure Python 3.9–3.13 is installed and run:\n'
                   'py -m pip install -r requirements.txt\n\n')
        if log_path is not None:
            message += f'Detailed error log:\n{log_path}\n\n'
        message += 'You can also run "py TipVoxel_1_0.py" in PowerShell to inspect errors.'
        show_failure(message)


if __name__ == '__main__':
    main()
