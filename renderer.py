"""Capture public sites in a temporary isolated browser context with an installed Edge/Chrome."""
from __future__ import annotations
from functools import lru_cache
from urllib.parse import urlsplit
from qualifier import is_public_url
from playwright.sync_api import sync_playwright, Error as PlaywrightError

class Capturer:
    def __enter__(self):
        self.p=sync_playwright().start()
        for channel in ("msedge","chrome",None):
            try:
                args={"headless":True,"chromium_sandbox":True}
                if channel: args["channel"]=channel
                self.browser=self.p.chromium.launch(**args)
                return self
            except PlaywrightError: continue
        self.p.stop()
        raise RuntimeError("Nie znaleziono działającego Edge/Chrome. Zainstaluj oficjalną przeglądarkę.")
    def __exit__(self,*args):
        try: self.browser.close()
        finally: self.p.stop()
    def capture(self,url):
        if not is_public_url(url): raise RuntimeError("Adres niepubliczny lub niedostępny DNS.")
        allow=lru_cache(maxsize=512)(lambda origin:is_public_url(origin))
        def route(r):
            p=urlsplit(r.request.url)
            if p.scheme in ("data","blob"): return r.continue_()
            origin=f"{p.scheme}://{p.netloc}"
            if p.scheme in ("http","https") and allow(origin): r.continue_()
            else: r.abort()
        images=[];notes=[]
        for mobile in (False,True):
            ctx=self.browser.new_context(viewport={"width":390 if mobile else 1280,"height":844 if mobile else 800},device_scale_factor=1,is_mobile=mobile,has_touch=mobile,service_workers="block",accept_downloads=False,java_script_enabled=True)
            try:
                ctx.route("**/*",route)
                if hasattr(ctx,"route_web_socket"): ctx.route_web_socket("**/*",lambda ws:ws.close())
                page=ctx.new_page();page.set_default_timeout(12000)
                try:
                    response=page.goto(url,wait_until="domcontentloaded",timeout=25000)
                except PlaywrightError:
                    if url.startswith("https://"):
                        alt="http://"+url[len("https://"):]
                        if not is_public_url(alt): raise RuntimeError("Adres niepubliczny.")
                        response=page.goto(alt,wait_until="domcontentloaded",timeout=25000)
                    else: raise
                if response is None or response.status>=400 or not is_public_url(page.url): raise RuntimeError("Strona nie zwróciła poprawnego publicznego HTML.")
                page.wait_for_timeout(1000)
                title=page.title()[:200]
                body=page.locator("body").inner_text(timeout=5000)[:1000].lower()
                if any(x in (title.lower()+" "+body[:350]) for x in ["checking your browser","verify you are human","access denied","just a moment","captcha verification"]):
                    raise RuntimeError("Strona wyświetla blokadę lub weryfikację. Oceń ją ręcznie.")
                if not mobile:
                    tech=page.evaluate("""() => ({title:document.title.length,h1:document.querySelectorAll('h1').length,description:!!document.querySelector('meta[name=description]'),viewport:!!document.querySelector('meta[name=viewport]'),contact:!!document.querySelector('a[href^="tel:"],a[href^="mailto:"],form'),missingAlt:document.querySelectorAll('img:not([alt])').length})""")
                    notes.extend(["Rendered homepage: "+urlsplit(page.url).scheme.upper(),"Title length: "+str(tech["title"]), "H1 count: "+str(tech["h1"]),"Meta description: "+("present" if tech["description"] else "not detected"),"Viewport: "+("present" if tech["viewport"] else "not detected"),"Linked contact or form: "+("detected" if tech["contact"] else "not detected"),"Images without alt: "+str(tech["missingAlt"])])
                if mobile:
                    metrics=page.evaluate("() => ({width:document.documentElement.scrollWidth,viewport:innerWidth,viewportTag:!!document.querySelector('meta[name=viewport]')})")
                    notes.append("Mobile overflow: "+("yes" if metrics["width"]>metrics["viewport"]+5 else "no"))
                images.append(page.screenshot(type="jpeg",quality=72,animations="disabled",timeout=12000))
            finally: ctx.close()
        return images,notes
