from pathlib import Path
import json
import re

home = Path.home()
info = json.loads((home / 'FarmSaathi-team.json').read_text(encoding='utf-8-sig'))
assert re.fullmatch('[0-9]{12}', info['account'])
assert re.fullmatch('[0-9a-f]{32}', info['pilot'])
folder = home / 'FarmSaathi-private-policies'
folder.mkdir(exist_ok=True)
for src in Path(__file__).with_name('iam-templates').glob('*.json'):
    raw = src.read_text(encoding='utf8').replace('ACCOUNT_ID',info['account']).replace('PILOT_ID',info['pilot'])
    json.loads(raw)
    (folder / src.name).write_text(raw,encoding='utf8')
print('Local copies only. Review in',folder)
