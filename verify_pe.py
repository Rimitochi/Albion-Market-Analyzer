"""Confirm that the two generated Windows executables contain icon resources."""
import sys
from pathlib import Path
import pefile
for name in sys.argv[1:]:
    p=Path(name)
    pe=pefile.PE(str(p))
    resource_ids={e.id for e in pe.DIRECTORY_ENTRY_RESOURCE.entries}
    assert {3,14} <= resource_ids, f'{p.name}: falta recurso de icone'
    # New Inno Setup can use 32-bit or 64-bit installer stubs. App must be x64.
    if p.name=='AlbionMarketAnalyzer.exe':
        assert pe.FILE_HEADER.Machine==0x8664, 'Aplicativo nao e x64'
    print(f'{p.name}: PE valido; icones presentes; {p.stat().st_size/1024**2:.1f} MB')
    pe.close()
