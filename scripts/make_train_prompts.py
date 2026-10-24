import gzip, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
template = (ROOT / 'data/labels/dev_astra/_prompts/PPS-DEV-01.txt').read_text(encoding='utf-8')
prefix = template.split('## 공고 문서 (전문)', 1)[0]
out = ROOT / 'data/labels/train_prompts_20000'
out.mkdir(parents=True, exist_ok=True)
with gzip.open(ROOT / 'data/raw/train_unlabeled.jsonl.gz', 'rt', encoding='utf-8') as f:
    for i, line in enumerate(f):
        if i >= 20000:
            break
        rec = json.loads(line)
        docs = '\n\n'.join(f"[문서: {d.get('type','')} · {d.get('doc_id','')}]\n{d.get('text','')}" for d in rec.get('docs', []))
        text = prefix + '\n## 공고 문서 (전문)\n' + docs + '\n\nReturn ONLY JSON with v1..v24, each {\"위반\":0 or 1,\"근거\":string|null}.\n'
        (out / f"{rec['id']}.txt").write_text(text, encoding='utf-8')
print('created', len(list(out.glob('*.txt'))), 'prompts')
