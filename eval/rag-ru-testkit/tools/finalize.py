import json,shutil,os,csv,hashlib,zipfile,collections,pandas as pd,re
KIT="/workspace/rag-ru-testkit"; shutil.rmtree(KIT,ignore_errors=True); os.makedirs(KIT)
shutil.copytree("corpus",f"{KIT}/corpus"); shutil.copy("manifest.csv",f"{KIT}/manifest.csv"); shutil.copy("kit_src/eval_rag.py",f"{KIT}/eval_rag.py")
QA=json.load(open("qa_draft.json",encoding="utf8"))
man=pd.read_csv("manifest.csv")
# integrity
for x in QA:
    for f,q in zip(x["source_files"],x["source_quotes"]):
        assert q in open(f"{KIT}/corpus/{f}",encoding="utf8").read(),(x["id"],f)
    assert x["question"].strip() and x["reference_answer"].strip()
with open(f"{KIT}/qa.jsonl","w",encoding="utf-8",newline="\n") as fo:
    for x in QA:
        o=dict(id=x["id"],question=x["question"],reference_answer=x["reference_answer"],answer_aliases=x["answer_aliases"],
               source_file=" ; ".join(x["source_files"]),source_quote=" ||| ".join(x["source_quotes"]),type=x["type"],topic=x["topic"],notes=x["notes"],
               source_files=x["source_files"],source_quotes=x["source_quotes"])
        fo.write(json.dumps(o,ensure_ascii=False)+"\n")
with open(f"{KIT}/qa.csv","w",encoding="utf-8-sig",newline="") as f:
    w=csv.writer(f); w.writerow(["id","question","reference_answer","source_file","source_quote","type","notes","topic","answer_aliases"])
    for x in QA: w.writerow([x["id"],x["question"],x["reference_answer"]," ; ".join(x["source_files"])," ||| ".join(x["source_quotes"]),x["type"],x["notes"],x["topic"]," | ".join(x["answer_aliases"])])
# stats
types=collections.Counter(x["type"] for x in QA)
tt=collections.Counter((x["topic"],x["type"]) for x in QA)
docs=man.groupby("topic").agg(n=("file","count"),kb=("chars",lambda s:round(s.sum()/1000))).reset_index()
tot_kb=round(man.chars.sum()/1000)
topics_q=collections.Counter(x["topic"] for x in QA)
json.dump(dict(types=types,docs=docs.to_dict("records"),tot_docs=len(man),tot_kb=tot_kb,topics_q=topics_q,nq=len(QA)),open("stats.json","w"),ensure_ascii=False,default=dict)
print(types,topics_q,len(man),tot_kb); print(docs)
