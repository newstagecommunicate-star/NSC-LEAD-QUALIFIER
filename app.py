"""NSC Lead Qualifier – local server, durable project, staged auditing."""
from __future__ import annotations
import argparse
import base64
import copy
import json
import sqlite3
import threading
import secrets
from decimal import Decimal,InvalidOperation
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit,parse_qs
import webbrowser
from qualifier import *

ROOT=Path(__file__).resolve().parent
class Project:
    def __init__(self,folder):
        self.folder=Path(folder);self.folder.mkdir(parents=True,exist_ok=True)
        self.shots=self.folder/"screenshots";self.shots.mkdir(exist_ok=True)
        self.db=sqlite3.connect(self.folder/"project.sqlite",check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS leads (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        self.db.commit();self.lock=threading.RLock();self.busy=False;self.stop=threading.Event()
        self.message="Gotowy";self.stage="idle";self.done=0;self.total=0;self.last_cost="0";self.uncertain=False
        self.rows={r["id"]:r for (data,) in self.db.execute("SELECT data FROM leads ORDER BY id") for r in [json.loads(data)]}
        self.meta={k:json.loads(v) for k,v in self.db.execute("SELECT key,value FROM meta")}
    def save(self,r):
        with self.lock:
            self.rows[r["id"]]=r
            self.db.execute("INSERT OR REPLACE INTO leads VALUES (?,?)",(r["id"],json.dumps(r,ensure_ascii=False)));self.db.commit()
    def setmeta(self,k,v):
        with self.lock:
            self.meta[k]=v;self.db.execute("INSERT OR REPLACE INTO meta VALUES (?,?)",(k,json.dumps(v,ensure_ascii=False)));self.db.commit()
    def import_data(self,p):
        with self.lock:
            if self.busy: raise ValueError("Zatrzymaj aktualny proces.")
            if self.rows and not p.get("replace"): raise ValueError("Potwierdź zastąpienie bieżącej bazy. Najpierw wyeksportuj wyniki.")
            try: data=base64.b64decode(p.get("data",""),validate=True)
            except (ValueError,TypeError): raise ValueError("Niepoprawny plik.") from None
            rows,meta=parse_import(data,str(p.get("filename","")))
            self.db.execute("DELETE FROM leads")
            self.db.execute("DELETE FROM meta")
            self.db.executemany("INSERT INTO leads VALUES (?,?)",[(r["id"],json.dumps(r,ensure_ascii=False)) for r in rows])
            self.db.commit();self.rows={r["id"]:r for r in rows};self.meta={}
            for f in self.shots.glob("*.jpg"):
                try: f.unlink()
                except OSError: pass
            self.setmeta("import",meta);self.setmeta("market",p.get("market","US") if p.get("market","US") in MARKETS else "US")
            self.message="Zaimportowano bazę";self.last_cost="0";self.uncertain=False;self.stage="idle";self.done=self.total=0
            return meta
    def state(self,query=None,page=1,kind="all"):
        with self.lock:
            rows=list(self.rows.values())
            counts={k:sum(r.get("visual_status")==k for r in rows) for k in ("pending","candidate","reject","review")}
            seo_counts={k:sum(r.get("visual_status")=="candidate" and r.get("seo_status")==k for r in rows) for k in ("pending","protect","weak_signal","unobserved","unknown")}
            subset=[r for r in rows if (kind=="all" or r.get("visual_status")==kind or (kind=="protect" and r.get("seo_status")=="protect")) and (not query or query.lower() in (r["domain"]+" "+r.get("name","")+" "+r.get("city","")).lower())]
            page=max(1,min(page,max(1,(len(subset)+49)//50)))
            displayed=[]
            for r in subset[(page-1)*50:page*50]:
                rr=copy.deepcopy(r);rr["recommendation"]=recommendation(r);rr["screenshot"]=(self.shots/f'{r["id"]}-0.jpg').is_file();rr["mobile"]=(self.shots/f'{r["id"]}-1.jpg').is_file()
                displayed.append(rr)
            count=seo_counts["pending"]
            return {"version":VERSION,"count":len(rows),"counts":counts,"seo_counts":seo_counts,"estimate":str(estimated_cost(count)),"total_cost":self.meta.get("total_cost","0"),"last_cost":self.last_cost,"uncertain":self.uncertain or bool(self.meta.get("uncertain")),"busy":self.busy,"stage":self.stage,"message":self.message,"done":self.done,"total":self.total,"market":self.meta.get("market","US"),"import":self.meta.get("import"),"page":page,"filtered":len(subset),"rows":displayed}
    def start(self,stage,rows,fn):
        with self.lock:
            if self.busy: raise ValueError("Inny proces jest w toku.")
            if not rows: raise ValueError("Brak rekordów do przetworzenia.")
            self.busy=True;self.stop.clear();self.stage=stage;self.done=0;self.total=len(rows);self.message="Rozpoczęto"
        def worker():
            try: fn(rows)
            except Exception as e:
                with self.lock: self.message=str(e)[:250] if isinstance(e,(RuntimeError,ValueError)) else "Proces przerwany przez błąd. Sprawdź konfigurację."
            finally:
                with self.lock:
                    self.busy=False
                    if self.stop.is_set(): self.message="Zatrzymano. Dotychczasowe wyniki zapisane."
                    self.stage="idle"
        threading.Thread(target=worker,daemon=True).start()
    def visual(self,p):
        limit=int(p.get("limit",50));threshold=int(p.get("threshold",60));mode=p.get("mode","ai");model=str(p.get("model",MODEL))
        if not 1<=limit<=MAX_LEADS or not 1<=threshold<=100 or mode not in ("ai","manual"): raise ValueError("Sprawdź limit i próg.")
        with self.lock:
            rows=[r for r in self.rows.values() if r["visual_status"]=="pending"][:limit]
            def worker(leads):
                from renderer import Capturer
                with Capturer() as cap:
                    for r in leads:
                        if self.stop.is_set(): break
                        self.message="Wygląd: "+r["domain"]
                        try:
                            images,notes=cap.capture(r["url"])
                            for i,b in enumerate(images): (self.shots/f'{r["id"]}-{i}.jpg').write_bytes(b)
                            r["technical"]=notes
                            if mode=="ai":
                                info=local_vision(images,model=model)
                                r.update(score=info["score"] if info["reviewable"] else None,issues=info["issues"],summary=info["summary"],visual_status=qualify_visual(info["score"],threshold) if info["reviewable"] else "review",visual_source=model)
                            else:r.update(visual_status="review",score=None,visual_source="manual",summary="Zrzuty gotowe do oceny.")
                        except Exception as exc:
                            r.update(visual_status="review",score=None,summary=str(exc)[:250] if isinstance(exc,(RuntimeError,ValueError)) else "Nie udało się pobrać zrzutu; oceń ręcznie.")
                            # If the screenshot succeeded but local AI failed, stop rather than mark every remaining lead.
                            if mode=="ai" and (self.shots/f'{r["id"]}-0.jpg').exists():
                                self.save(r);self.done+=1;raise RuntimeError("Przerwano: sprawdź lokalny model Ollama. Zrzut zapisano, pozostałe domeny oczekują.")
                        self.save(r);self.done+=1
                self.message="Etap wizualny zakończony."
            self.start("visual",rows,worker)
    def grade(self,p):
        with self.lock:
            if self.busy: raise ValueError("Zatrzymaj proces przed oceną ręczną.")
            r=self.rows.get(int(p.get("id",0)))
            if not r: raise ValueError("Nie znaleziono firmy.")
            score=int(p.get("score",-1));threshold=int(p.get("threshold",60))
            if not 0<=score<=100 or not 1<=threshold<=100: raise ValueError("Ocena 0–100.")
            r.update(score=score,visual_status=qualify_visual(score,threshold),visual_source="manual",summary=str(p.get("summary",""))[:500])
            text=str(p.get("issues","")).strip()
            if text: r["issues"]=[x[:250] for x in text.splitlines() if x.strip()][:4]
            self.save(r)
    def requeue(self,p):
        with self.lock:
            if self.busy: raise ValueError("Najpierw zatrzymaj proces.")
            r=self.rows.get(int(p.get("id",0)))
            if not r: raise ValueError("Nie znaleziono rekordu.")
            r.update(visual_status="pending",score=None,issues=[],summary="",visual_source=None)
            self.save(r)
    def reset_seo(self,p):
        with self.lock:
            if self.busy: raise ValueError("Najpierw zatrzymaj proces.")
            r=self.rows.get(int(p.get("id",0)))
            if not r or r["seo_status"]!="unknown" or not p.get("consent"): raise ValueError("Reset tylko dla niepotwierdzonego wyniku, po sprawdzeniu kosztu.")
            r.update(seo_status="pending",seo=None);self.save(r)
    def seo(self,p):
        market=p.get("market",self.meta.get("market","US"));login=str(p.get("login","")).strip();password=str(p.get("password","")).strip()
        try: cap=Decimal(str(p.get("budget","0")))
        except InvalidOperation: raise ValueError("Wpisz poprawny budżet USD.") from None
        if not cap.is_finite() or cap<=0 or cap>100 or not p.get("consent") or not login or not password or market not in MARKETS: raise ValueError("Wymagany limit USD, potwierdzenie i dane DataForSEO.")
        with self.lock:
            # Do not mix markets in the same project, because these are country-level metrics.
            if market!=self.meta.get("market","US"): raise ValueError("Rynek musi być identyczny z rynkiem importu.")
            limit=int(p.get("limit",1000))
            if not 1<=limit<=MAX_LEADS: raise ValueError("Limit domen: 1–10000.")
            rows=[r for r in self.rows.values() if r["visual_status"]=="candidate" and r["seo_status"]=="pending"][:limit]
            estimate=estimated_cost(len(rows))
            if estimate>cap: raise ValueError("Limit zbyt niski. Szacowany koszt $"+str(estimate)+".")
            def worker(leads):
                spent=Decimal(0);self.last_cost="0";self.uncertain=False
                for start in range(0,len(leads),1000):
                    if self.stop.is_set(): break
                    batch=leads[start:start+1000];reservation=estimated_cost(len(batch))
                    if spent+reservation>cap: self.message="Zatrzymano przed kolejną paczką: limit kosztów.";return
                    self.message=f"DataForSEO: paczka {start//1000+1}, {len(batch)} domen"
                    # No retries. A request that fails may still be billed.
                    self.setmeta("uncertain",True)
                    try: results,cost=bulk_traffic([r["domain"] for r in batch],market,login,password)
                    except Exception:
                        self.uncertain=True
                        for r in batch:
                            r.update(seo_status="unknown",seo=None,seo_error="Błąd/niepotwierdzony koszt API; nie ponawiaj bez sprawdzenia salda.");self.save(r)
                        raise RuntimeError("DataForSEO przerwało zapytanie. Sprawdź saldo, dane API i historię kosztów. Brak automatycznych powtórek.") from None
                    spent+=cost;self.last_cost=str(spent)
                    self.setmeta("total_cost",str(Decimal(self.meta.get("total_cost","0"))+cost))
                    self.setmeta("uncertain",False)
                    for r in batch:
                        status,metrics=results.get(r["domain"],("unknown",None));r.update(seo_status=status,seo=metrics,seo_market=market,seo_source="DataForSEO Labs country estimate");self.save(r);self.done+=1
                    if spent>cap: self.message="Dostawca zgłosił koszt wyższy od planu; kolejne paczki wstrzymane.";return
                self.message="Etap SEO zakończony. Koszt zgłoszony przez API: $"+str(spent)
            self.start("seo",rows,worker)
    def verify(self,p):
        with self.lock:
            if self.busy: raise ValueError("Inny proces jest w toku.")
            r=self.rows.get(int(p.get("id",0)));key=str(p.get("key","")).strip();query=str(p.get("query","")).strip()
            if not r or r.get("visual_status")!="candidate" or not key or not query or not p.get("consent"): raise ValueError("Wymagany kandydat, fraza, klucz Serper i zgoda na 1 zapytanie.")
            def worker(rows):
                result=serper_check(r,self.meta.get("market","US"),key,query)
                r["verification"]=result
                # Observed local non-branded TOP10 is a reason to protect, not a proof of traffic.
                if result["rank"] is not None and not p.get("branded"): r["seo_status"]="protect"
                self.save(r);self.done=1;self.message="Weryfikacja Serper zakończona (jedno zapytanie)."
            self.start("verify",[r],worker)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def send(self,status,body,kind):
        self.send_response(status);self.send_header("Content-Type",kind);self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff");self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        try:
            self.end_headers();self.wfile.write(body)
        except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
    def j(self,status,value):self.send(status,json.dumps(value,ensure_ascii=False).encode(),"application/json; charset=utf-8")
    def host_ok(self):return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}")
    def token_ok(self):
        origin=self.headers.get("Origin")
        return self.host_ok() and secrets.compare_digest(self.headers.get("X-NSC-Token",""),self.server.token) and (not origin or origin in (f"http://127.0.0.1:{self.server.server_port}",f"http://localhost:{self.server.server_port}"))
    def do_GET(self):
        if not self.host_ok():return self.j(403,{"error":"Local only."})
        path=urlsplit(self.path);q=parse_qs(path.query);p=self.server.project
        if path.path=="/": return self.send(200,(ROOT/"index.html").read_text(encoding="utf-8").replace("__NSC_TOKEN__",self.server.token).encode(),"text/html; charset=utf-8")
        if path.path=="/health":return self.j(200,{"status":"ok","version":VERSION})
        if path.path=="/api/state" and self.token_ok():
            try:return self.j(200,p.state(q.get("q",[""])[0],int(q.get("page",["1"])[0]),q.get("kind",["all"])[0]))
            except ValueError:return self.j(400,{"error":"Niepoprawne parametry."})
        match=re.fullmatch(r"/shot/(\d+)/(0|1)",path.path)
        if match and secrets.compare_digest(q.get("session",[""])[0],self.server.token):
            f=p.shots/f"{match[1]}-{match[2]}.jpg"
            if f.is_file():return self.send(200,f.read_bytes(),"image/jpeg")
        return self.j(404,{"error":"Not found."})
    def do_POST(self):
        if not self.token_ok():return self.j(403,{"error":"Local session required."})
        p=self.server.project
        try:
            size=int(self.headers.get("Content-Length",0))
            if not 0<size<=17_000_000:raise ValueError("Nieprawidłowy rozmiar.")
            payload=json.loads(self.rfile.read(size))
            if not isinstance(payload,dict):raise ValueError("Nieprawidłowe dane.")
            action=self.path
            if action=="/api/import":return self.j(200,p.import_data(payload))
            if action=="/api/visual":p.visual(payload)
            elif action=="/api/grade":p.grade(payload)
            elif action=="/api/requeue":p.requeue(payload)
            elif action=="/api/seo":p.seo(payload)
            elif action=="/api/reset-seo":p.reset_seo(payload)
            elif action=="/api/verify":p.verify(payload)
            elif action=="/api/stop":p.stop.set()
            elif action=="/api/export":
                with p.lock:
                    rows=[copy.deepcopy(r) for r in p.rows.values() if not payload.get("qualified") or r.get("visual_status")=="candidate"]
                return self.j(200,{"csv":csv_export(rows),"count":len(rows)})
            else:return self.j(404,{"error":"Not found."})
            return self.j(200,{"ok":True})
        except (ValueError,TypeError,InvalidOperation) as e:return self.j(400,{"error":str(e)[:250] if not isinstance(e,json.JSONDecodeError) else "Niepoprawne dane."})
        except Exception:return self.j(500,{"error":"Błąd aplikacji. Sprawdź konfigurację i spróbuj ponownie."})

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--port",type=int,default=8765);ap.add_argument("--no-browser",action="store_true");ap.add_argument("--data-dir",default=str(Path.home()/".nsc-lead-qualifier"));args=ap.parse_args()
    server=ThreadingHTTPServer(("127.0.0.1",args.port),Handler);server.token=secrets.token_urlsafe(32);server.project=Project(args.data_dir)
    url=f"http://127.0.0.1:{server.server_port}/"
    print(f"NSC Lead Qualifier {VERSION}: {url}\nClose this window to stop the application.",flush=True)
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()
if __name__=="__main__":main()
