#!/usr/bin/env python3
"""Static acceptance for the public Founder & Leadership profile."""
from __future__ import annotations
import json, re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
PAGE=ROOT/"founder"/"index.html"

class FounderPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids=[]; self.hrefs=[]; self.h1=[]; self.jsonld=[]
        self.in_h1=False; self.in_jsonld=False
    def handle_starttag(self,tag,attrs):
        v={k.lower():(x or "") for k,x in attrs}
        if v.get("id"): self.ids.append(v["id"])
        if tag.lower()=="a" and v.get("href"): self.hrefs.append(v["href"])
        if tag.lower()=="h1": self.in_h1=True
        if tag.lower()=="script" and v.get("type")=="application/ld+json": self.in_jsonld=True
    def handle_endtag(self,tag):
        if tag.lower()=="h1": self.in_h1=False
        if tag.lower()=="script": self.in_jsonld=False
    def handle_data(self,data):
        if self.in_h1:self.h1.append(data)
        if self.in_jsonld:self.jsonld.append(data)

def main():
    if not PAGE.is_file(): raise SystemExit("Founder page missing")
    source=PAGE.read_text(encoding="utf-8"); p=FounderPage();p.feed(source);p.close()
    text=re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",source)).lower()
    required_ids={"direction","engineering","research","research-thesis","research-programmes","initiatives","governance","leadership","evidence","collaboration"}
    required_terms=("quantum foundations","consciousness","cognitive neuroscience","active inference","complex systems","information theory","systemic resonance","working hypotheses","hypothesis 03","logos / inquiry","synchronicity-observatory","mcp foundry","aegis","payable","trustfield","signalforge","company os","lead agent","sales agent","global agent atlas","veridcode","arqant","buildrelay","law","contracts","governance","business operations","rag","prompt engineering","mcp interoperability","oauth","ai coding agents","observability","decision traceability","defi","tokenomics","forward-deployed engineering","technical consulting","technology licensing")
    checks=[
      ("English language and viewport",'<html lang="en">' in source and 'name="viewport"' in source),
      ("canonical profile URL",'href="https://www.noetfield.com/founder/"' in source),
      ("Founder name is the only H1"," ".join(p.h1).strip()=="Sina Kazemnezhad" and len(re.findall(r"<h1\b",source,re.I))==1),
      ("ten editorial sections",required_ids.issubset(set(p.ids))),
      ("research and venture coverage",all(t in text for t in required_terms)),
      ("independent-venture boundary","independent founder venture" in text and "no common noetfield ownership" in text),
      ("technical evidence links",all(x in p.hrefs for x in ("/proof/","/developers/","/about/"))),
      ("collaboration links",all(x in p.hrefs for x in ("/connect/","/work-with-us/","mailto:operations@noetfield.com"))),
      ("no Persian script",not re.search(r"[\u0600-\u06ff\u0750-\u077f]",source)),
      ("unique IDs",len(p.ids)==len(set(p.ids))),
    ]
    try:
      data=json.loads("".join(p.jsonld)); person=data["mainEntity"]
      schema_ok=data.get("@type")=="ProfilePage" and person.get("@type")=="Person" and person.get("name")=="Sina Kazemnezhad" and "Interdisciplinary Researcher" in person.get("jobTitle","") and person.get("worksFor",{}).get("url")=="https://www.noetfield.com/about/"
    except (json.JSONDecodeError,KeyError,TypeError):schema_ok=False
    checks.append(("ProfilePage and Person structured data",schema_ok))
    unsafe=[x for x in p.hrefs if urlsplit(x).scheme not in ("","https","mailto")]
    checks.append(("secure URL schemes",not unsafe))
    for name,ok in checks:print(("OK   " if ok else "FAIL ")+name)
    failed=[name for name,ok in checks if not ok]
    if failed:
      print("Founder profile acceptance failed: "+"; ".join(failed));return 1
    print(f"Founder profile acceptance passed: {len(checks)} checks");return 0

if __name__=="__main__":raise SystemExit(main())
