import hashlib, ipaddress, socket, time, os
from urllib.parse import urlparse, urljoin
from urllib.robotparser import RobotFileParser
from datetime import datetime, timezone
import httpx, feedparser, nh3
from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from app.v2.models import ImportedContent, ContentSource

MAX_BYTES=2_000_000
def validate_public_url(url, allowed_host):
    p=urlparse(url)
    if p.scheme not in ("http","https") or not p.hostname or p.username or p.password:
        raise ValueError("Only credential-free HTTP(S) URLs are allowed")
    if p.hostname.lower()!=allowed_host.lower() and not p.hostname.lower().endswith("."+allowed_host.lower()):
        raise ValueError("URL host is outside the registered allowed host")
    fixture_hosts={h.strip().lower() for h in os.getenv("V2_FIXTURE_HOSTS","").split(",") if h.strip()}
    allow_fixture=os.getenv("V2_ALLOW_PRIVATE_FIXTURES","false").lower()=="true" and p.hostname.lower() in fixture_hosts
    for item in socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme=="https" else 80)):
        ip=ipaddress.ip_address(item[4][0])
        if not ip.is_global and not allow_fixture: raise ValueError("Private, loopback and link-local destinations are blocked")
    return url

def fetch_source(source):
    cfg=source.config or {}
    pagination=cfg.get("pagination",{}) or {}
    max_pages=max(1,min(int(pagination.get("max_pages",1)),10))
    max_items=max(1,min(int(cfg.get("max_items",50)),200))
    page_urls=[]
    template=pagination.get("url_template")
    if template:
        for page_no in range(int(pagination.get("start_page",1)),int(pagination.get("start_page",1))+max_pages):
            page_urls.append(template.format(page=page_no))
    else:
        page_urls=[source.entry_url]
    headers={"User-Agent":"BlogPlatformV2Bot/1.0 (+authorized-content-ingestion)"}
    robots_parser=None
    if (cfg.get("respect_robots",True)):
        origin=urlparse(source.entry_url)
        robots_url=f"{origin.scheme}://{origin.netloc}/robots.txt"
        validate_public_url(robots_url,source.allowed_host)
        with httpx.Client(timeout=10,follow_redirects=False,headers=headers) as robots_client:
            robots_response=robots_client.get(robots_url)
        if robots_response.status_code==200:
            robots_parser=RobotFileParser(); robots_parser.parse(robots_response.text.splitlines())
            if not robots_parser.can_fetch(headers["User-Agent"],source.entry_url):
                raise PermissionError("robots.txt disallows this source URL")
        elif robots_response.status_code not in (404,410):
            raise PermissionError(f"Unable to verify robots.txt policy (HTTP {robots_response.status_code})")
    records=[]
    for page_index,page_url in enumerate(page_urls):
        if page_index:
            time.sleep(min(max(int(source.request_interval_seconds),1),30))
        url=validate_public_url(page_url,source.allowed_host)
        if robots_parser and not robots_parser.can_fetch(headers["User-Agent"],url):
            raise PermissionError("robots.txt disallows a paginated source URL")
        with httpx.Client(timeout=15,follow_redirects=False,headers=headers) as client:
            with client.stream("GET",url) as response:
                if response.is_redirect: raise ValueError("Redirects are disabled; register the final permitted URL")
                response.raise_for_status()
                chunks=[]; total=0
                for chunk in response.iter_bytes():
                    total+=len(chunk)
                    if total>MAX_BYTES: raise ValueError("Response exceeds 2 MB limit")
                    chunks.append(chunk)
                raw=b"".join(chunks).decode(response.encoding or "utf-8",errors="replace")
        if source.source_type=="rss":
            feed=feedparser.parse(raw)
            for e in feed.entries:
                link=e.get("link")
                if link:
                    published=None
                    if e.get("published_parsed"):
                        from datetime import datetime, timezone
                        published=datetime(*e.published_parsed[:6],tzinfo=timezone.utc)
                    records.append({"url":urljoin(url,link),"title":e.get("title","Untitled"),"body":e.get("summary",""),"author":e.get("author") or None,"published_at":published,"tags":[x.get("term") for x in e.get("tags",[]) if x.get("term")]})
        elif source.source_type=="api":
            import json
            data=json.loads(raw)
            rows=data if isinstance(data,list) else data.get(cfg.get("items_key","items"),[])
            for e in rows[:max_items]:
                records.append({"url":urljoin(url,str(e.get(cfg.get("url_field","url"),url))),"title":str(e.get(cfg.get("title_field","title"),"Untitled")),"body":str(e.get(cfg.get("body_field","body"),"")),"author":e.get(cfg.get("author_field","author")),"published_at":e.get(cfg.get("date_field","published_at")),"image_url":e.get(cfg.get("image_field","image_url")),"tags":e.get(cfg.get("tags_field","tags"),[])})
            # Cursor/next URL is supported only when the API returns an absolute or relative URL.
            next_url=data.get(cfg.get("next_field","next")) if isinstance(data,dict) else None
            if next_url and not template and len(page_urls)<10:
                next_full=urljoin(url,str(next_url))
                validate_public_url(next_full,source.allowed_host)
                page_urls.append(next_full)
        else:
            if source.source_type=="dynamic_html":
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True)
                    try:
                        page=browser.new_page()
                        def route_guard(route):
                            try:
                                validate_public_url(route.request.url,source.allowed_host)
                                route.continue_()
                            except Exception:
                                route.abort()
                        page.route("**/*",route_guard)
                        page.goto(url,wait_until="domcontentloaded",timeout=20000)
                        page.wait_for_selector(cfg.get("selectors",{}).get("item","article"),timeout=10000)
                        raw=page.content()
                    finally: browser.close()
            selectors=cfg.get("selectors",{})
            if str(selectors.get("item","article")).startswith("xpath:"):
                from lxml import html as lxml_html
                tree=lxml_html.fromstring(raw)
                cards=tree.xpath(selectors["item"][6:])[:max_items]
                def pick(card,key,default=None,multiple=False):
                    selector=selectors.get(key,default)
                    if not selector: return [] if multiple else None
                    if selector.startswith("xpath:"):
                        found=card.xpath(selector[6:])
                        return found if multiple else (found[0] if found else None)
                    from bs4 import BeautifulSoup
                    node=BeautifulSoup(lxml_html.tostring(card),"lxml")
                    return node.select(selector) if multiple else node.select_one(selector)
                def txt(node):
                    if node is None: return ""
                    return node.text_content().strip() if hasattr(node,"text_content") else node.get_text(" ",strip=True)
                def attr(node,key):
                    if node is None: return None
                    if hasattr(node,"get"): return node.get(key)
                    return None
            else:
                soup=BeautifulSoup(raw,"lxml")
                cards=soup.select(selectors.get("item","article"))[:max_items]
                def pick(card,key,default=None,multiple=False):
                    selector=selectors.get(key,default)
                    if not selector: return [] if multiple else None
                    return card.select(selector) if multiple else card.select_one(selector)
                def txt(node):
                    return node.get_text(" ",strip=True) if node else ""
                def attr(node,key):
                    return node.get(key) if node else None
            for card in cards:
                title=pick(card,"title","h2, h3, a")
                link=pick(card,"link","a[href]")
                body=pick(card,"body","p")
                if title:
                    href=attr(link,"href") or url
                    author_el=pick(card,"author")
                    date_el=pick(card,"date")
                    image_el=pick(card,"image")
                    image_href=attr(image_el,"src") or attr(image_el,"data-src")
                    tag_els=pick(card,"tags",multiple=True)
                    date_value=attr(date_el,"datetime") or txt(date_el) if date_el is not None else None
                    records.append({"url":urljoin(url,href),"title":txt(title),"body":txt(body),"author":txt(author_el) if author_el else None,"published_at":date_value,"image_url":urljoin(url,image_href) if image_href else None,"tags":[txt(x) for x in tag_els]})
    for r in records:
        r["title"]=str(r["title"])[:500]
        r["body"]=nh3.clean(str(r.get("body","")),tags=set(),attributes={})[:10000]
        if r.get("image_url"):
            try: validate_public_url(r["image_url"],source.allowed_host)
            except Exception: r["image_url"]=None
        raw_tags=r.get("tags") or []
        if isinstance(raw_tags,str): raw_tags=[x.strip() for x in raw_tags.split(",")]
        r["tags"]=[str(tag)[:80] for tag in raw_tags if str(tag).strip()][:20]
        if isinstance(r.get("published_at"),str):
            from email.utils import parsedate_to_datetime
            try:
                from datetime import datetime
                r["published_at"]=datetime.fromisoformat(r["published_at"].replace("Z","+00:00"))
            except Exception:
                try: r["published_at"]=parsedate_to_datetime(r["published_at"])
                except Exception: r["published_at"]=None
        r["fingerprint"]=hashlib.sha256((r["title"]+"|"+r["url"]).encode()).hexdigest()
    return records
