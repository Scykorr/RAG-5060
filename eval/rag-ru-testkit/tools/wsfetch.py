import requests,re,html,sys,json
H={"User-Agent":"rag-ru-testkit/1.0 (research; contact via owner)"}
def fetch(title):
    r=requests.get("https://ru.wikisource.org/w/api.php",params=dict(action="parse",page=title,prop="text|links",format="json",redirects=1,disableeditsection=1),headers=H,timeout=40).json()
    if "error" in r: return None,None
    h=r["parse"]["text"]["*"]
    return r["parse"]["title"],h
def totext(h):
    h=re.sub(r"(?s)<(script|style|table|sup)[^>]*>.*?</\1>","",h)
    h=re.sub(r"(?s)<div class=\"(?:ws-noexport|mw-references|prp-|noprint)[^>]*>.*?</div>","",h)
    h=re.sub(r"</(p|div|h\d|li|dd|dt)>","\n\n",h); h=re.sub(r"<br\s*/?>","\n",h)
    h=re.sub(r"<[^>]+>","",h); h=html.unescape(h)
    h=re.sub(r"[ \t\u00a0]+"," ",h); h=re.sub(r"\n[ ]+","\n",h); h=re.sub(r"\n{3,}","\n\n",h)
    return h.strip()
if __name__=="__main__":
    for t in sys.argv[1:]:
        ti,h=fetch(t)
        if h is None: print(t,"NONE"); continue
        x=totext(h); print("==",t,"->",ti,len(x)); print(x[:300].replace("\n"," | "))
