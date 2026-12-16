import pandas as pd, json, re, glob, os, shutil, html
from wsfetch import totext
OUT="corpus"; shutil.rmtree(OUT,ignore_errors=True); os.makedirs(OUT)
manifest=[]
def safe(s): return re.sub(r'[\\/:*?"<>|]+',"",s).strip().rstrip(".")[:90]
def write(topic,title,body,src,lic,url,ext="md",kind=""):
    fn=f"{topic}__{safe(title)}.{ext}"
    body=body.replace("\u0301","")
    txt=(f"# {title}\n\n" if ext=="md" else f"{title}\n\n")+body.strip()+"\n"
    open(f"{OUT}/{fn}","w",encoding="utf8",newline="\n").write(txt)
    manifest.append(dict(file=fn,topic=topic,title=title,source=src,license=lic,url=url,chars=len(txt),kind=kind))
    return fn
# ---------- Wikipedia (RuBQ 2.0 paragraphs)
titles={int(k):v for k,v in json.load(open("titles.json")).items()}
df=pd.read_pickle("rubq_cand.pkl")
p=pd.read_parquet("raw/data/paragraphs-00000-of-00001-d1f2ba7d11822891.parquet")
TOP={"история":[29,32,35,36,40,41,4567,3599,907262,2431404,9850,38,550,2944,3010],
"география":[64,1469,1489,1478,1485,1121,1084,1105,8241,8238,8244,9512,101,9756,4292,4439,2868,1275460,7454,2777,4342,4005,71,4289,1472],
"наука":[741,834,4265,5681,1718388,8056,377,1299,1461,1377,7135,912586,5120699,8020,2851704],
"технологии":[263,265,2113328,9744,919912,3419486,6566967,7097841,3983,7465689,6850696],
"культура":[537,1024,1207,2571,3762336,3045240,1338391,4044735,1678494,8598,8625,1261618]}
need=set(json.load(open("need_puids.json")))
CAP=12000
for topic,pages in TOP.items():
    for pg in pages:
        sub=p[p.ru_wiki_pageid==pg].sort_values("uid")
        sub=sub[sub.text.str.len()>=20]
        sel=[];tot=0
        for _,r in sub.iterrows():
            if r.uid in need: sel.append(r.uid); tot+=len(r.text)
        for _,r in sub.iterrows():
            if r.uid in sel: continue
            if tot+len(r.text)>CAP: continue
            sel.append(r.uid); tot+=len(r.text)
        body="\n\n".join(sub[sub.uid.isin(sel)].text.str.strip())
        write(topic,titles[pg],body,"RuBQ 2.0 paragraphs (ru.wikipedia.org)","CC BY-SA 4.0",f"https://ru.wikipedia.org/?curid={pg}",kind="wiki")
# ---------- laws
def nrm(t):
    t=t.replace("\u00a0"," ").replace("\r","")
    t="\n".join(re.sub(r"[ \t]+"," ",l).strip() for l in t.split("\n"))
    return re.sub(r"\n{3,}","\n\n",t).strip()
def law(pattern): 
    f=[x for x in glob.glob("raw/legal/sample_docs/*") if pattern in x][0]; return nrm(open(f,encoding="utf8",errors="replace").read())
L395=law("Федеральный закон от 02.12.90"); L488=law("N 488"); L214=law("N 214"); L224=law("№ 224")
def cut(t,a,b):
    i=t.index(a); j=t.index(b,i); return t[i:j].strip()
LAWS=[("закон","ФЗ № 395-I «О банках и банковской деятельности» (выдержка: статьи 1–4.1)",cut(L395,"Статья 1.","Статья 5.1"),"https://huggingface.co/datasets/parlorsky/legal-rag-benchmark-ru"),
("закон","ФЗ № 488-ФЗ «О промышленной политике в Российской Федерации» (выдержка: статьи 1–4)",cut(L488,"Статья 1.","Статья 5."),"https://huggingface.co/datasets/parlorsky/legal-rag-benchmark-ru"),
("закон","ФЗ № 214-ФЗ «Об участии в долевом строительстве» (выдержка: статьи 1–2)",cut(L214,"Статья 1.","Статья 3."),"https://huggingface.co/datasets/parlorsky/legal-rag-benchmark-ru"),
("закон","Государственно-частное партнёрство (справка)",L224.split("\n",2)[2] if L224.startswith("Государственно-частное партнёрство") else L224,"https://huggingface.co/datasets/parlorsky/legal-rag-benchmark-ru")]
for tp,ti,body,url in LAWS:
    write(tp,ti,body,"parlorsky/legal-rag-benchmark-ru sample_docs (тексты законодательных актов РФ; ст. 1259 ГК РФ — не объект авторского права)","MIT (репозиторий); тексты НПА не охраняются авторским правом",url,ext="txt",kind="law")
# ---------- multiq
l=[json.loads(x) for x in open("raw/data/multiq/train.jsonl",encoding='utf8')]
MQ=[23,28,36,60,113,110,10]
byid={x["meta"]["id"]:x for x in l}
def title_of(t): 
    m=re.match(r"\s*(.+?)\s*(?:\(|—|–| - |,)",t); return m.group(1).strip() if m else t[:40]
mq=[]
for i in MQ:
    x=byid[i]; inp=x["inputs"]
    def fix(s): return re.sub(r"\s+\n","\n",s.replace("\\n","\n")).strip()
    sup=fix(inp["support_text"]); tx=fix(inp["text"])
    f1=write("мультихоп",title_of(sup),sup,"MERA MultiQ (train), Wikipedia","MIT (MERA); текст Википедии CC BY-SA 4.0","https://huggingface.co/datasets/MERA-evaluation/MERA",kind="multiq")
    f2=write("мультихоп",title_of(tx),tx,"MERA MultiQ (train), Wikipedia","MIT (MERA); текст Википедии CC BY-SA 4.0","https://huggingface.co/datasets/MERA-evaluation/MERA",kind="multiq")
    mq.append(dict(id=i,question=inp["question"],answer=x["outputs"],files=[f1,f2]))
json.dump(mq,open("multiq_sel.json","w"),ensure_ascii=False,indent=1)
# ---------- literature
NAV={"Лаборатория Фантастики","Википроекты Википедия","Фото, аудио и видео","Данные","Цитаты и афоризмы","Britannica Online","Store norske leksikon","Новости","Содержание","См. также одноимённые страницы."}
def clean(x):
    Ls=[l.strip() for l in x.split("\n")]
    for i,l in enumerate(Ls):
        if i>20 and (l=="Примечания" or l=="См. также" ): Ls=Ls[:i];break
    out=[l for l in Ls if l not in NAV and not re.fullmatch(r"(?:[IVX]+ · )+[IVX]+",l) and not re.match(r"^\d+ (Глава|Примечания)",l) and not l.startswith("↑")]
    return re.sub(r"\n{3,}","\n\n",re.sub(r"\n\n+","\n\n","\n".join(out))).strip()
def split_parts(t,n):
    paras=t.split("\n\n"); tot=sum(map(len,paras)); parts=[[]]; acc=0
    for pz in paras:
        parts[-1].append(pz); acc+=len(pz)
        if acc>=tot/n*len(parts) and len(parts)<n: parts.append([])
    return ["\n\n".join(x) for x in parts]
def split_heads(t,pat):
    idx=[m.start() for m in re.finditer(pat,t,re.M)]
    return [t[a:b].strip() for a,b in zip(idx,idx[1:]+[len(t)])]
LIT=[("А. П. Чехов — Смерть чиновника","chekhov_smert",None),("А. П. Чехов — Хамелеон","chekhov_hameleon",None),("А. П. Чехов — Толстый и тонкий","chekhov_tolstyi",None),("А. П. Чехов — Ванька","chekhov_vanka",None),("А. П. Чехов — Злоумышленник","chekhov_zloumyshl",None),
("А. П. Чехов — Каштанка","chekhov_kashtanka",("heads",[(0,3),(3,5),(5,7)])),("И. С. Тургенев — Муму","turgenev_mumu",("parts",3)),("А. С. Пушкин — Выстрел","pushkin_vystrel",("roman",2)),("А. С. Пушкин — Метель","pushkin_metel",("parts",2)),
("Л. Н. Толстой — Кавказский пленник","tolstoy_kavkaz",("roman",[(0,2),(2,4),(4,6)])),("Н. В. Гоголь — Нос","gogol_nos",None)]
for ti,key,mode in LIT:
    if key=="gogol_nos":
        for k,nm in [("gogol_nos1","глава I"),("gogol_nos2","глава II"),("gogol_nos3","глава III")]:
            t=clean(open(f"raw/lit/{k}.txt",encoding="utf8").read()); t=re.sub(r"^[IVX]+\s*\n+","",t)
            write("литература",f"{ti}, {nm}",t,"ru.wikisource.org (общественное достояние)","Общественное достояние (автор † до 1900 г.); подготовка текста Викитеки — CC BY-SA 4.0","https://ru.wikisource.org/wiki/Нос_(Гоголь)",ext="txt",kind="lit")
        continue
    t=clean(open(f"raw/lit/{key}.txt",encoding="utf8").read())
    if mode is None: parts=[(t,"")]
    elif mode[0]=="parts": parts=[(x,f", часть {i+1}") for i,x in enumerate(split_parts(t,mode[1]))]
    elif mode[0]=="roman":
        hs=split_heads(t,r"^[IVX]+\s*$")
        hs=[re.sub(r"^[IVX]+\s*\n+","",h) for h in hs] if key!="pushkin_vystrel" else hs
        if key=="pushkin_vystrel":
            hs=split_heads(t,r"^(?:I|II)\s*$"); hs=[re.sub(r"^(?:I|II)\s*\n+","",h) for h in hs]; hs[0]=hs[0]
            pre=t[:t.index("\nI\n")+0].strip() if "\nI\n" in t else ""
            # epigraph prefix goes to part 1
            hs=[ (pre+"\n\n"+hs[0]).strip() ]+hs[1:] if pre and len(pre)<400 else hs
            parts=[(h,f", глава {n}") for h,n in zip(hs,["I","II"])]
        else:
            g=mode[1]; parts=[("\n\n".join(hs[a:b]),f", главы {'–'.join([['I','II','III','IV','V','VI'][a],['I','II','III','IV','V','VI'][b-1]])}") for a,b in g]
    elif mode[0]=="heads":
        hs=split_heads(t,r"^Глава (?:первая|вторая|третья|четвёртая|пятая|шестая|седьмая)\.\s*$")
        g=mode[1]; nm=["1","2","3","4","5","6","7"]
        parts=[("\n\n".join(hs[a:b]),f", главы {nm[a]}–{nm[b-1]}") for a,b in g]
    for body,suf in parts:
        write("литература",ti+suf,body,"ru.wikisource.org (общественное достояние)","Общественное достояние (автор † до 1900 г.); подготовка текста Викитеки — CC BY-SA 4.0","https://ru.wikisource.org/",ext="txt",kind="lit")
pd.DataFrame(manifest).to_csv("manifest.csv",index=False,encoding="utf-8-sig")
m=pd.DataFrame(manifest); print(len(m), m.groupby("topic").agg(n=("file","count"),kb=("chars",lambda x:round(x.sum()/1000))).to_string(), m.chars.sum())
