"""Reject host-tool DLL contamination before distributing the Windows bundle."""
import ast
import os
from pathlib import Path
import pefile

ROOT=Path(__file__).resolve().parents[1]

def verify():
    bundle=ROOT/'dist'/'AuroraVPN'/'_internal'
    forbidden=[p.name for p in bundle.glob('*.dll')
               if p.name.lower().startswith('api-ms-') or p.name.lower()=='ucrtbase.dll']
    if forbidden:
        raise ValueError('Windows system DLLs were copied from the build host: '+', '.join(forbidden))
    toc=ast.literal_eval((ROOT/'build/AuroraVPN/Analysis-00.toc').read_text(encoding='utf-8'))
    def walk(value):
        if isinstance(value,(list,tuple)):
            if len(value)==3 and value[-1]=='BINARY' and isinstance(value[1],str):
                if 'codex-runtimes' in value[1].lower():
                    raise ValueError('Unrelated host runtime DLL was bundled: '+value[1])
            for child in value: walk(child)
    walk(toc)
    qt=pefile.PE(str(bundle/'PyQt6/Qt6/bin/Qt6Core.dll'))
    needed={i.name for e in qt.DIRECTORY_ENTRY_IMPORT if e.dll.lower()==b'icuuc.dll' for i in e.imports if i.name}
    library=bundle/'icuuc.dll'
    if not library.exists(): library=Path(os.environ['SystemRoot'])/'System32/icuuc.dll'
    icu=pefile.PE(str(library))
    exports={s.name for s in icu.DIRECTORY_ENTRY_EXPORT.symbols if s.name}
    missing=needed-exports
    if missing: raise ValueError('Qt ICU dependency has missing functions: '+', '.join(sorted(n.decode() for n in missing)))
    print(f'Bundle checks passed: isolated libraries; all {len(needed)} required ICU functions available.')

if __name__=='__main__': verify()
