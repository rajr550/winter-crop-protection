"""Package only the pilot public shell, runtime, and reviewed source metadata."""
from pathlib import Path
import json
import zipfile
from prepare_hosting import ROOT, WEB

def build():
    deps = ROOT/'.localdeps/pilot-runtime'
    if not list(deps.glob('pydantic_core/*linux*.so')):
        raise RuntimeError('Build the Linux Python 3.12 dependencies first')
    with zipfile.ZipFile(ROOT/'.localdeps/farm-api.zip','w',zipfile.ZIP_DEFLATED) as z:
        for file in deps.rglob('*'):
            if file.is_file() and file.suffix in ('.py','.so') and '__pycache__' not in file.parts:
                z.write(file,file.relative_to(deps))
        for file in ['agent/__init__.py','agent/contracts.py','agent/commands.py',
                     'frontend/understand.py','frontend/pilot_api.py']:
            z.write(ROOT/file,file)
        app=ROOT/'frontend/app'
        for name in WEB:
            dest='frontend/web/'+name
            if name=='app.js':
                z.writestr(dest,(app/'pilot.js').read_text(encoding='utf-8-sig')+'\n'+(app/name).read_text(encoding='utf8'))
            elif name=='sw.js':
                z.writestr(dest,(app/name).read_text().replace("'/farm.bundle.js'","'/farm.bundle.js','/sources.json'").replace('shell-v5','shell-v6'))
            else:
                z.write(app/name,dest)
        for name in ['farm.bundle.js','farm.webp']:
            z.write(ROOT/'frontend/design'/name,'frontend/web/'+name)
        kb=ROOT/'agentic-intelligence/intelligence/knowledge_base'
        src=json.loads((kb/'frost_sources.json').read_text(encoding='utf8'))
        records=json.loads((kb/'frost_records.json').read_text(encoding='utf8'))
        assert all(src[r['source']]['url'].startswith('https://') for r in records)
        z.writestr('frontend/web/sources.json',json.dumps(dict(
            sources={k:{key:v[key] for key in ['issuer','title','url']} for k,v in src.items()},
            records=[dict(crop=r['crop'],source=r['source']) for r in records])))
if __name__=='__main__':
    build()
