#!/usr/bin/env python3
"""Quick Japanese model comparison for quran-karim (qwen3.8 vs deepseek-v4.1)."""
from __future__ import annotations
import json, re, sys, time
from pathlib import Path
HERE=Path(__file__).resolve().parent; ORG=HERE.parent
sys.path.insert(0,str(ORG/'tools'))
import bookio, translate as T
from glossary import load_merged
REPO=Path('/home/seyal/Eshia-books/quran-karim')
OUT=HERE/'quran-ja-model-check.json'
MODELS=[('opencode-go','qwen3.8-flash'),('opencode-go','deepseek-v4.1-flash')]
def excerpt5(text):
    m=re.search(r'^.*?\(5\)', text, re.S)
    return m.group(0).strip() if m else text[:800]
def main():
    src=bookio.load_book(REPO,'ar'); terms,policy,_=load_merged(REPO)
    specs=[('quran-fatiha',2,[0,1,2]),('quran-ikhlas',113,[0,1,2]),('quran-nur-opening',25,[0,1,2])]
    batch=[]; src_map={}
    for label,ci,idxs in specs:
        for bi in idxs:
            blk=src['chapters'][ci]['blocks'][bi]; gi=T.gi_of(src,ci,bi)
            b=dict(blk)
            if label=='quran-nur-opening' and bi==2:
                b={'type':'p','text':excerpt5(blk['text']),'footnotes':[]}
            src_map[gi]=b; batch.append((gi,b))
    texts=[b['text'] for _,b in batch]
    prompt=(T.SYSTEM_TEMPLATE.format(src='ar',target='ja',
            glossary=T.glossary_block_for(terms,texts,'ja'),
            fixed=T.fixed_block(terms,'ja'),style=T.style_block(policy))
            +"\n"+T.TASK_TEMPLATE.format(payload=T.payload_for(batch)))
    results={'prompt_chars':len(prompt),'items':len(batch),'runs':[]}
    expected={gi for gi,_ in batch}
    for prov,mid in MODELS:
        t0=time.time(); text=None; err=None
        try:
            res=T.generate(prompt, model=(prov,mid), strict=True, retries=3, verbose=False)
            text=res.text
        except Exception as exc:
            err=f'{type(exc).__name__}: {exc}'
        secs=round(time.time()-t0,1)
        row={'model':f'{prov}/{mid}','latency_s':secs,'error':err,
             'raw_output':text,'json_ok':False,'markers_raw_ok':False,
             'markers_norm_ok':False,'digits_ok':False,'qa_flags':0,'qa_details':[]}
        if text and not err:
            try:
                parsed=T.parse_response(text,expected); row['json_ok']=True
                raw_m=norm_m=dig=True
                for gi,blk in batch:
                    tr=parsed.get(gi) or {}; t=tr.get('t','')
                    if not t.strip(): row['qa_details'].append(f'#{gi}: empty')
                    sm=re.findall(r'\((\d{1,3})\)',blk['text']); tm=re.findall(r'\((\d{1,3})\)',t)
                    tn=T.normalize_fullwidth_markers(t)
                    if sm!=tm: raw_m=False
                    if sm!=re.findall(r'\((\d{1,3})\)',tn): norm_m=False
                    if re.findall(r'\d+',blk['text'])!=re.findall(r'\d+',tn): dig=False
                    trn={'t':tn,'f':tr.get('f') or []}
                    probs=T.qa_segment(blk,trn,'ja',terms)
                    if probs:
                        row['qa_flags']+=len(probs)
                        row['qa_details'].append(f'#{gi}: '+'; '.join(probs)[:200])
                    row.setdefault('translations',{})[str(gi)]=t
                row['markers_raw_ok']=raw_m; row['markers_norm_ok']=norm_m; row['digits_ok']=dig
            except Exception as exc:
                row['error']=f'parse: {type(exc).__name__}: {exc}'
        results['runs'].append(row)
        print(f"{row['model']}: lat={secs}s json={row['json_ok']} markers_raw={row['markers_raw_ok']} markers_norm={row['markers_norm_ok']} digits={row['digits_ok']} qa={row['qa_flags']} err={row['error']}")
        if row['qa_details']: print('   qa:',row['qa_details'][:5])
    OUT.write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
if __name__=='__main__': main()
