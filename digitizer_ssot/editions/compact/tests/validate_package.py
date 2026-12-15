#!/usr/bin/env python3
import json,pathlib,re,sys
R=pathlib.Path(__file__).resolve().parents[1]; errors=[]
m=json.loads((R/'manifest.json').read_text());
if m.get('version')!=(R/'VERSION').read_text().strip(): errors.append('version mismatch')
for x in m.get('specialist_skills',[]):
 p=R/x['path']
 if not p.is_file(): errors.append('missing '+x['path'])
 elif not re.match(r'^---\n.*?\n---\n',p.read_text(),re.S): errors.append('bad frontmatter '+x['path'])
for p in R.rglob('*.json'):
 try: json.loads(p.read_text())
 except Exception as e: errors.append(f'invalid JSON {p}: {e}')
print('Skills:',len(m.get('specialist_skills',[])))
print('RESULT:', 'PASS' if not errors else 'FAIL')
for e in errors: print('ERROR:',e)
sys.exit(bool(errors))
