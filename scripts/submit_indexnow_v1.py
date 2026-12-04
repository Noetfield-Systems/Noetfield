#!/usr/bin/env python3
"""Notify IndexNow of verified public sitemap changes; audit search metadata."""
import argparse
import concurrent.futures
import hashlib
import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit, urljoin

ROOT = Path(__file__).resolve().parents[1]
HOST = "www.noetfield.com"
BASE = "https://" + HOST
MAX_URLS = 1000

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent":"Noetfield-Search-Release/1.0","Accept":"*/*"})
    with urllib.request.build_opener(NoRedirect).open(req, timeout=15) as r:
        data = r.read(4_000_001)
        if len(data) > 4_000_000:
            raise ValueError("response too large")
        return data, r.headers

def allowed(url):
    u = urlsplit(url)
    return u.scheme == "https" and u.netloc == HOST and not u.query and not u.fragment and not u.path.startswith(("/api/","/admin/","/login","/workbench"))

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.description, self.canonical, self.robots = "", "", "", ""
        self.text = []
        self.in_title = False
        self.hidden = []
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title": self.in_title = True
        if tag in ("script","style","noscript","template","svg"): self.hidden.append(tag)
        if tag == "meta":
            name = (a.get("name") or "").lower()
            if name == "description": self.description = a.get("content") or ""
            if name in ("robots","bingbot"): self.robots += " " + (a.get("content") or "")
        if tag == "link" and "canonical" in (a.get("rel") or "").lower().split(): self.canonical = a.get("href") or ""
    def handle_endtag(self, tag):
        if tag == "title": self.in_title = False
        if self.hidden and self.hidden[-1] == tag: self.hidden.pop()
    def handle_data(self, data):
        if self.in_title: self.title += data
        elif not self.hidden: self.text.append(data)

def inspect(url):
    try:
        data, headers = fetch(url)
        if "text/html" not in headers.get("Content-Type","").lower(): return url, None, "non-html"
        p = Page(); p.feed(data.decode("utf-8",errors="replace"))
        if "noindex" in (p.robots + " " + headers.get("X-Robots-Tag","")).lower(): return url, None, "noindex"
        if not p.canonical: return url, None, "missing canonical"
        if urljoin(url,p.canonical) != url: return url, None, "noncanonical: " + urljoin(url,p.canonical)
        text = " ".join(" ".join(p.text).split())
        if not p.title.strip() or not text: return url, None, "empty page"
        digest = hashlib.sha256(json.dumps([p.title.strip(),p.description.strip(),text],ensure_ascii=False).encode()).hexdigest()
        return url, {"digest":digest,"title":p.title.strip(),"description":p.description.strip()}, None
    except Exception as e:
        return url, None, type(e).__name__ + ((" "+str(e.code)) if isinstance(e,urllib.error.HTTPError) else "")

def main():
    global HOST, BASE
    parser=argparse.ArgumentParser()
    parser.add_argument("--state",type=Path,default=Path(".indexnow-state.json"))
    parser.add_argument("--report",type=Path,default=Path("indexnow-receipt.json"))
    parser.add_argument("--audit-only",action="store_true")
    parser.add_argument("--host",choices=("www.noetfield.com","aegis.noetfield.com"),default=HOST)
    parser.add_argument("--key-file",type=Path,default=ROOT/"indexnow-key.txt")
    parser.add_argument("--verify-only",action="store_true",help="Validate all commercial offer URLs without submitting")
    args=parser.parse_args()
    HOST=args.host; BASE="https://"+HOST
    key=args.key_file.read_text().strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{8,128}",key): raise ValueError("invalid IndexNow key")
    key_location=BASE+"/"+key+".txt"
    if fetch(key_location)[0].decode().strip()!=key: raise ValueError("live key mismatch")
    root=ET.fromstring(fetch(BASE+"/sitemap.xml")[0])
    urls=sorted({(n.text or "").strip() for n in root.findall(".//{*}loc") if allowed((n.text or "").strip())})
    if not urls or len(urls)>MAX_URLS: raise ValueError("unexpected sitemap size")
    prior=json.loads(args.state.read_text()) if args.state.exists() else {}
    if not isinstance(prior,dict): raise ValueError("invalid state")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(inspect,urls))
    current={url:info["digest"] for url,info,err in results if info}
    descriptions={}
    short=[]; missing=[]; skipped={}
    for url,info,err in results:
        if err: skipped[url]=err; continue
        d=info["description"]
        if not d: missing.append(url)
        elif len(d)<100: short.append({"url":url,"length":len(d),"description":d})
        if d: descriptions.setdefault(d,[]).append(url)
    changed=sorted(u for u,h in current.items() if prior.get(u)!=h)
    removed=[]
    for url in sorted(set(prior)-set(urls)):
        if not allowed(url): continue
        try: fetch(url)
        except urllib.error.HTTPError as e:
            if e.code in (404,410): removed.append(url)
        except Exception: pass
    batch=changed+removed
    report={"host":HOST,"sitemap_urls":len(urls),"eligible":len(current),"changed":len(changed),"removed":len(removed),"submitted":0,"http":None,"short_description_review":short,"missing_descriptions":missing,"duplicate_descriptions":[v for v in descriptions.values() if len(v)>1],"skipped":skipped}
    args.report.parent.mkdir(parents=True,exist_ok=True)
    def save_report(): args.report.write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n")
    save_report()
    if not current: raise RuntimeError("no verified eligible pages")
    if args.verify_only:
        offers=[u for u in urls if "/solutions/offers/" in u]
        if HOST=="www.noetfield.com" and (not offers or any(u not in current for u in offers)):
            print(json.dumps(report)); raise RuntimeError("commercial route verification failed")
        print(json.dumps(report)); return
    if args.audit_only: print(json.dumps(report)); return
    if batch:
        req=urllib.request.Request("https://api.indexnow.org/indexnow",data=json.dumps({"host":HOST,"key":key,"keyLocation":key_location,"urlList":batch}).encode(),headers={"Content-Type":"application/json; charset=utf-8"},method="POST")
        try:
            with urllib.request.urlopen(req,timeout=30) as resp: code=resp.status
        except urllib.error.HTTPError as e: code=e.code
        report["http"]=code
        if code not in (200,202): save_report(); raise RuntimeError("IndexNow HTTP "+str(code))
        report["submitted"]=len(batch)
    # Preserve last accepted fingerprints on transient fetch failure.
    next_state={**prior,**current}
    for u in removed: next_state.pop(u,None)
    args.state.parent.mkdir(parents=True,exist_ok=True)
    args.state.write_text(json.dumps(next_state,sort_keys=True)+"\n")
    save_report()
    print(json.dumps({k:report[k] for k in ("host","sitemap_urls","eligible","changed","removed","submitted","http")}))
    print("INDEXNOW_SUBMIT_PASS" if batch else "INDEXNOW_NO_CHANGES")

if __name__=="__main__": main()
