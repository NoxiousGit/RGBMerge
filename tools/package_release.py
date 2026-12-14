"""Create Windows release archives after tests, before publication."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED
import subprocess
import json
import shutil
import sys
from urllib.request import urlopen
from fetch_corresponding_sources import main as source_packages

def cmd(*args):
    return subprocess.check_output(args, text=True).strip()

root=Path('dist/RGBMerge')
work=Path('build/native')
version='RGBMerge-v1.0.2-'
sources=Path('build/CorrespondingSources')
source_packages(sources)
shutil.copyfile(work/'zlib.tar.gz', sources/'zlib-1.4.tar.gz')
assert cmd('git','-C',str(work/'cpython'),'rev-parse','HEAD') == 'cbc944f4bc59639a444dd971c737788ba2283a91'
subprocess.run(['git','-C',str(work/'cpython'),'archive','--format=tar.gz','--prefix=cpython-3.13.16/', '-o',str((sources/'cpython-3.13.16.tar.gz').resolve()),'HEAD'],check=True)
for pkg,v in [('pillow','13.0.0'),('pyinstaller','6.22.3'),('pyserial','3.5'),('six','1.17.0')]:
    with urlopen(f'https://pypi.org/pypi/{pkg}/{v}/json',timeout=60) as resp:
        item,=[x for x in json.load(resp)['urls'] if x['packagetype']=='sdist']
    with urlopen(item['url'],timeout=120) as resp:
        data=resp.read()
    if sha256(data).hexdigest()!=item['digests']['sha256']: raise ValueError(pkg)
    (sources/Path(item['filename']).name).write_bytes(data)
(sources/'SHA256SUMS').write_text(''.join(sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in sorted(sources.iterdir()) if p.name!='SHA256SUMS'),encoding='ascii')
subprocess.run(['git','archive','--format=zip','--prefix=RGBMerge-1.0.2/','-o',version+'Sources.zip','HEAD'],check=True)
for folder,label in [(sources,'ThirdPartySources'),(root,'Windows-x64')]:
    with ZipFile(version+label+'.zip','w',ZIP_DEFLATED) as z:
        for file in sorted(folder.rglob('*')):
            if file.is_file():
                if file.suffix.lower() in ('.csv','.log','.pdb','.tmp','.lnk'):raise ValueError(file)
                z.write(file, file.relative_to(folder.parent).as_posix())
assets=sorted(Path('.').glob(version+'*.zip'))
assert len(assets)==3
for archive in assets:
    with ZipFile(archive) as z:
        assert not z.testzip()
Path('SHA256SUMS.txt').write_bytes(''.join(sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in assets).encode())
print(Path('SHA256SUMS.txt').read_text())
