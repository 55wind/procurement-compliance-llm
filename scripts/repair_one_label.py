import json
from pathlib import Path
p = Path('data/labels/vertex_flashlite_train_1000/_raw/PPS-D-000014.txt')
s = p.read_text(encoding='utf-8')
arr = json.loads(s[s.find('['):s.rfind(']')+1])
obj = {next(iter(x)): next(iter(x.values())) for x in arr}
out = {}
for i in range(1,25):
    x = obj[f'v{i}']; vk = next(k for k,v in x.items() if isinstance(v,int) and v in (0,1)); ev = next((v for k,v in x.items() if k != vk), None)
    out[f'v{i}'] = {'위반': x[vk], '근거': ev}
(p.parent.parent / 'PPS-D-000014.json').write_text(json.dumps(out,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')
print('repaired')
