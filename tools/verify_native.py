"""Check the replacement runtime inside a disposable copy, never the host Python."""
from pathlib import Path
import shutil, subprocess, sys, tempfile, hashlib
import pefile

app = Path(sys.argv[1]).resolve()
native = Path('build/native').resolve()
runtime = app / '_internal'
original = runtime / 'zlib1.dll'
assert hashlib.sha256(original.read_bytes()).hexdigest() == '1dd27f0411ebb31bd148a61589cee254410915f1e6c37aa3ffa52fac71a5426c'
for name in ('zlib1.dll', 'python313.dll'):
    shutil.copyfile(native/name, runtime/name)
    assert pefile.PE(str(runtime/name), fast_load=True).FILE_HEADER.Machine == 0x8664
shutil.copyfile(native/'zlib-1.4/LICENSE', app/'third_party/zlib-1.4-LICENSE.txt')
shutil.copyfile(native/'cpython/LICENSE', app/'third_party/CPython-rebuild-LICENSE.txt')
for name in ('zlib1.dll', 'python313.dll'):
    exports = {s.name for s in pefile.PE(str(runtime/name)).DIRECTORY_ENTRY_EXPORT.symbols}
    users = []
    for binary in app.rglob('*'):
        if binary.suffix.lower() not in ('.dll','.exe','.pyd'):
            continue
        with pefile.PE(str(binary), fast_load=True) as pe:
            pe.parse_data_directories(directories=[1,13])
            for table in ('DIRECTORY_ENTRY_IMPORT','DIRECTORY_ENTRY_DELAY_IMPORT'):
                for dep in getattr(pe,table,[]):
                    if dep.dll.decode().lower() == name:
                        assert all(sym.name and sym.name in exports for sym in dep.imports), binary
                        users.append(binary.name)
    print(name, 'all imports resolved', users)
    if name == 'zlib1.dll':
        assert 'tcl86t.dll' in users

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    shutil.copyfile(Path(sys.base_prefix)/'python.exe', home/'python.exe')
    for name in ('python313.dll','zlib1.dll','tcl86t.dll','tk86t.dll','_tkinter.pyd'):
        shutil.copyfile(runtime/name,home/name)
    (home/'python313._pth').write_text('.\n'+str(Path(sys.base_prefix)/'Lib')+'\n'+str(Path(sys.base_prefix)/'DLLs')+'\n')
    import os
    env = dict(os.environ,TCL_LIBRARY=str(runtime/'_tcl_data'),TK_LIBRARY=str(runtime/'_tk_data'))
    subprocess.run([str(home/'python.exe'),'-c',"""
import zlib, tkinter as tk, ctypes
assert zlib.ZLIB_RUNTIME_VERSION == '1.4', zlib.ZLIB_RUNTIME_VERSION
root=tk.Tk()
dll=ctypes.CDLL('zlib1.dll')
dll.zlibVersion.restype=ctypes.c_char_p
assert dll.zlibVersion()==b'1.4'
assert root.tk.eval('zlib decompress [zlib compress RGBMerge]')=='RGBMerge'
assert zlib.decompress(zlib.compress(b'RGBMerge'))==b'RGBMerge'
tk.Label(root,text='RGBMerge').pack()
root.update()
print('Python and Tcl zlib 1.4, Tk',root.tk.eval('info patchlevel'))
root.destroy()
"""],check=True,env=env,timeout=30)
