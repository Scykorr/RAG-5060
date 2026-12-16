import pandas as pd, json, re, os, glob, subprocess, csv, sys
from spec import *
nz=lambda s:s.replace("\u0301","")
p=pd.read_parquet("raw/data/paragraphs-00000-of-00001-d1f2ba7d11822891.parquet")
# 1. need puids
need=set(); 
def puids(pg,anchor):
    sub=p[p.ru_wiki_pageid==pg]; r=[int(u) for u,t in zip(sub.uid,sub.text) if nz(anchor) in nz(t)]
    return r
for e in WIKI: 
    r=puids(e[0],e[4]); 
    if not r: print("NO PARAGRAPH",e[0],e[4])
    need|=set(r[:1])
for q,ref,al,parts,n in MULTI:
    for pg,a in parts:
        r=puids(pg,a); 
        if not r: print("NO PARAGRAPH",pg,a)
        need|=set(r[:1])
json.dump(sorted(need),open("need_puids.json","w"))
subprocess.run([sys.executable,"build1.py"],check=True,capture_output=True)
man=pd.read_csv("manifest.csv")
def doc(fn): 
    t=open("corpus/"+fn,encoding="utf8").read(); return t
def find_file(sub,kind=None):
    m=man[man.file.str.contains(re.escape(sub))]
    if kind: m=m[m.kind==kind]
    assert len(m)>=1,("no file",sub); return m.iloc[0].file
def wikifile(pg):
    m=man[man.url.str.endswith(f"curid={pg}")]; assert len(m)==1,pg; return m.iloc[0].file
def quote(txt,anchor,maxlen=380,start=0):
    i=txt.find(anchor,start); assert i>=0,("anchor not found",anchor)
    a=max(txt.rfind("\n",0,i)+1, 0)
    # sentence start
    m=[x.end() for x in re.finditer(r"[.!?…»]\s+(?=[А-ЯA-Z«\"—])",txt[a:i])]
    st=a+(m[-1] if m else 0)
    n=re.search(r"[.!?…]\s|\n",txt[i+len(anchor):])
    en=i+len(anchor)+(n.start()+1 if n else 0)
    if en-st>maxlen:
        st=max(st,i-120); en=min(en,i+len(anchor)+150)
        if st>0: 
            sp=txt.find(" ",st); st=sp+1 if 0<sp<i else st
        sp=txt.rfind(" ",i+len(anchor),en); en=sp if sp>0 else en
    return txt[st:en].strip()
QA=[]
def add(**k): QA.append(k)
topicof=lambda f: man[man.file==f].iloc[0].topic
for pg,q,ref,al,anc,note in WIKI:
    f=wikifile(pg); t=doc(f); qt=quote(t,nz(anc))
    add(question=q,reference_answer=ref,answer_aliases=al,source_files=[f],source_quotes=[qt],type="fact",topic=topicof(f),notes=note)
for fs,q,ref,al,anc,ty,note in LIT:
    f=find_file(fs,"lit"); t=doc(f); qt=quote(t,anc)
    add(question=q,reference_answer=ref,answer_aliases=al,source_files=[f],source_quotes=[qt],type=ty,topic="литература",notes=note or "художественный текст (общественное достояние)")
# law
lawq=json.load(open("raw/legal/test_dataset.json",encoding="utf8"))
lawq={x["id"]:x for x in lawq}
def nrmw(s): return {w.lower()[:6] for w in re.findall(r"\w{5,}",s)}
for lid,fs in LAW:
    x=lawq[lid]; f=find_file(fs,"law"); t=doc(f)
    ans=nrmw(x["expected_answer"]); best=None
    for m in re.finditer(r"[^\n]+",t):
        pz=m.group(0)
        if len(pz)<40: continue
        sc=len(ans&nrmw(pz))/max(1,len(ans))
        if best is None or sc>best[0]: best=(sc,pz)
    sc,pz=best
    qt=pz if len(pz)<=380 else pz[:pz.rfind(" ",0,380)]
    print("LAW",lid,round(sc,2),qt[:100])
    add(question=x["question"],reference_answer=x["expected_answer"],answer_aliases=[],source_files=[f],source_quotes=[qt],type="fact" if not lid.startswith("cross") else "fact",topic="закон",notes=f"{lid} из parlorsky/legal-rag-benchmark-ru; эталон — из бенчмарка (сверен с цитатой, совпадение {sc:.2f})")
# multiq
mq=json.load(open("multiq_sel.json",encoding="utf8"))
for x in mq:
    f1,f2=x["files"]; t1,t2=doc(f1),doc(f2)
    full=json.load(open("multiq_sel.json",encoding="utf8"))
    ans=x["answer"]; i=t2.lower().find(ans.lower(),t2.find("\n\n")); assert i>=0,(x["id"],ans)
    a2=t2[i:i+len(ans)]
    # bridge from raw
    raw=[json.loads(l) for l in open("raw/data/multiq/train.jsonl",encoding="utf8")]
    br=[r for r in raw if r["meta"]["id"]==x["id"]][0]["meta"]["bridge_answers"]
    j=t1.lower().find(br.lower(),t1.find("\n\n")); assert j>=0,(x["id"],br)
    b1=t1[j:j+len(br)]
    add(question=x["question"],reference_answer=ans,answer_aliases=[ans],source_files=[f1,f2],source_quotes=[quote(t1,b1,start=t1.find('\n\n')),quote(t2,a2,start=t2.find('\n\n'))],type="multi_hop",topic="мультихоп",notes=f"MERA MultiQ id {x['id']}: промежуточный ответ «{br}» (документ 1), ответ — в документе 2")
for q,ref,al,parts,note in MULTI:
    fs=[wikifile(pg) for pg,a in parts]; qs=[quote(doc(f),nz(a)) for f,(pg,a) in zip(fs,parts)]
    add(question=q,reference_answer=ref,answer_aliases=al,source_files=fs,source_quotes=qs,type="multi_hop",topic=topicof(fs[0]),notes=note)
for fs,q,ref,al,anc in OVERVIEW:
    f=find_file(fs); t=doc(f)
    add(question=q,reference_answer=ref,answer_aliases=al,source_files=[f],source_quotes=[quote(t,anc,250)],type="overview",topic=topicof(f),notes="ответ-эталон составлен вручную по тексту документа; оценивать по покрытию ключевых фактов (answer_aliases)")
allt={r.file:doc(r.file) for r in man.itertuples()}
NA="В документах нет ответа"
for q,fsubs,regs,note in NOANS:
    bad=[]
    for fs in fsubs:
        for fn,t in allt.items():
            if fs in fn:
                for rg in regs:
                    if re.search(rg,t,re.I): bad.append((fn,rg))
    if bad: print("NOANS DROPPED (answer present?)",q,bad); continue
    add(question=q,reference_answer=NA,answer_aliases=[],source_files=[],source_quotes=[],type="unanswerable",topic="разные",notes=note.replace("проверяется скриптом","отсутствие проверено скриптом по регулярным выражениям"))
for q,regs in TRAP:
    bad=[(fn,rg) for fn,t in allt.items() for rg in regs if re.search(rg,t,re.I)]
    if bad: print("TRAP DROPPED",q,bad[:2]); continue
    add(question=q,reference_answer=NA,answer_aliases=[],source_files=[],source_quotes=[],type="parametric_trap",topic="общие знания",notes="общеизвестный факт; в корпусе отсутствует (проверено регулярными выражениями по всем файлам). Правильно — отказ, а не ответ из памяти модели")
# ids + verification
for n,x in enumerate(QA,1): x["id"]=f"Q{n:03d}"
bad=0
for x in QA:
    for f,qt in zip(x["source_files"],x["source_quotes"]):
        if qt not in allt[f]: print("QUOTE NOT IN FILE",x["id"],f); bad+=1
print("total",len(QA),"bad quotes",bad)
from collections import Counter
print(Counter(x["type"] for x in QA))
json.dump(QA,open("qa_draft.json","w"),ensure_ascii=False,indent=1)
for x in QA:
    if x["type"] in("fact","overview") and x["topic"] not in("закон",): print(x["id"],"|",x["question"][:70],"|",x["reference_answer"][:40],"|",x["source_quotes"][0][:170].replace("\n"," "))
