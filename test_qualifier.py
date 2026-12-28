import unittest
import base64,io,json,tempfile,time
from decimal import Decimal
from unittest.mock import patch
from qualifier import *
from app import Project

class Tests(unittest.TestCase):
    def test_import_dedup(self):
        rows,meta=parse_import(b"Website,Company,Phone,City,State\nhttps://www.acme.com,ACME,5551234567,Austin,TX\nacme.com,Other,,,\nlocalhost,Invalid,,,\n", "data.csv")
        self.assertEqual(len(rows),1);self.assertEqual(meta["duplicates"],1);self.assertEqual(meta["invalid"],1)
        self.assertEqual(rows[0]["city"],"Austin")
    def test_xlsx(self):
        import openpyxl
        wb=openpyxl.Workbook();wb.active.append(["WWW","Firma","Telefon"]);wb.active.append(["foo.com","Example","555"])
        buf=io.BytesIO();wb.save(buf)
        rows,meta=parse_import(buf.getvalue(),"file.xlsx")
        self.assertEqual(rows[0]["name"],"Example");self.assertEqual(meta["sheet"],"Sheet")
    def test_url_security(self):
        for url in ["http://127.0.0.1","http://example.com:777","ftp://example.com","http://user:pass@example.com","http://localhost"]:
            with self.subTest(url=url),self.assertRaises(ValueError):clean_url(url)
        self.assertEqual(clean_url("http://www.foo.com/foo?q=1#test"),("http://www.foo.com/foo","foo.com"))
    def test_private_ip(self):
        with patch("qualifier.socket.getaddrinfo",return_value=[(None,None,None,None,("192.168.1.5",443))]):self.assertFalse(is_public_url("https://example.com"))
    def test_cost(self):
        self.assertEqual(estimated_cost(1000),Decimal("0.13200"))
        self.assertEqual(estimated_cost(1001),Decimal("0.14412"))
        self.assertEqual(estimated_cost(10000),Decimal("1.32000"))
        self.assertEqual(estimated_cost(0),Decimal(0))
    def test_visibility_zero_is_not_absence(self):
        self.assertEqual(likely_visibility({"organic":{"etv":0,"count":0}})[0],"unobserved")
        self.assertEqual(likely_visibility({"organic":{"etv":10,"count":2}})[0],"weak_signal")
        self.assertEqual(likely_visibility({"organic":{"etv":50,"count":2}})[0],"protect")
        self.assertEqual(likely_visibility({"organic":None})[0],"unknown")
    def test_bulk_payload(self):
        def fake(url,payload,headers):
            self.assertIn("bulk_traffic_estimation",url);self.assertEqual(payload[0]["targets"],["one.com","two.com"]);self.assertEqual(payload[0]["location_code"],2840)
            self.assertEqual(headers["Authorization"],"Basic dTpw")
            return {"status_code":20000,"tasks":[{"status_code":20000,"cost":0.01224,"result":[{"items":[{"target":"one.com","metrics":{"organic":{"count":22,"etv":44}}}]}]}]}
        out,cost=bulk_traffic(["one.com","two.com"],"US","u","p",post=fake)
        self.assertEqual(out["one.com"][0],"protect");self.assertNotIn("two.com",out);self.assertEqual(cost,Decimal("0.01224"))
    def test_serper_sample(self):
        lead={"domain":"abc.com"}
        def fake(url,payload,headers,timeout):
            self.assertEqual(payload["gl"],"gb");self.assertEqual(payload["num"],10)
            return {"organic":[{"link":"https://notabc.com"},{"link":"https://abc.com/service"}]}
        r=serper_check(lead,"UK","dummy","plumber London",post=fake);self.assertEqual(r["rank"],2);self.assertEqual(r["scanned"],2)
    def test_local_ai_schema(self):
        def fake(url,payload,timeout):
            self.assertEqual(url,"http://127.0.0.1:11434/api/chat");self.assertEqual(len(payload["messages"][0]["images"]),2)
            self.assertIn("untrusted",payload["messages"][0]["content"])
            return {"message":{"content":json.dumps({"reviewable":True,"score":45,"issues":["Tiny type"],"summary":"Sample"})}}
        self.assertEqual(local_vision([b"a",b"b"],post=fake)["score"],45)
        with self.assertRaises(ValueError):local_vision([b"a"],"cloud:cloud",post=fake)
    def test_recommendation_conservative(self):
        self.assertIn("tę samą domenę",recommendation({"visual_status":"candidate","seo_status":"unobserved"}))
        self.assertIn("chroń",recommendation({"visual_status":"candidate","seo_status":"protect"}))
        self.assertEqual(qualify_visual(60,60),"reject")
    def test_csv_formula(self):
        out=csv_export([{"name":"=1+1","visual_status":"candidate","seo_status":"pending","phone":"+1555"}])
        self.assertIn("'=1+1",out);self.assertIn("'+1555",out);self.assertIn("$94.99",out)
class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory();self.p=Project(self.dir.name)
        self.p.import_data({"filename":"x.csv","data":base64.b64encode(b"website,name,city,state\none.com,One,Austin,TX\ntwo.com,Two,Dallas,TX").decode(),"market":"US"})
    def tearDown(self):
        self.p.db.close();self.dir.cleanup()
    def wait(self):
        for _ in range(100):
            if not self.p.busy:return
            time.sleep(.02)
        self.fail("Worker did not complete.")
    def test_only_candidates_and_cap(self):
        self.p.grade({"id":1,"score":35});self.p.grade({"id":2,"score":90})
        with self.assertRaises(ValueError): self.p.seo({"login":"u","password":"p","budget":"0","consent":True,"market":"US"})
        with self.assertRaises(ValueError): self.p.seo({"login":"u","password":"p","budget":"0.001","consent":True,"market":"US"})
        def fake(domains,*args):
            self.assertEqual(domains,["one.com"])
            return {"one.com":("protect",{"etv":99,"keywords":20})},Decimal("0.01212")
        with patch("app.bulk_traffic",side_effect=fake):
            self.p.seo({"login":"u","password":"secret","budget":"0.02","consent":True,"market":"US"});self.wait()
        self.assertEqual(self.p.rows[1]["seo_status"],"protect");self.assertEqual(self.p.rows[2]["seo_status"],"pending")
        self.assertNotIn("secret",str(self.p.state()))
        self.assertEqual(self.p.meta["total_cost"],"0.01212")
    def test_reopen_checkpoint(self):
        self.p.grade({"id":1,"score":22,"issues":"Small text"})
        other=Project(self.dir.name)
        self.assertEqual(other.rows[1]["score"],22);other.db.close()
    def test_no_replace_without_approval(self):
        with self.assertRaises(ValueError):self.p.import_data({"filename":"x.csv","data":"bad"})
    def test_unknown_on_api_failure_no_retries(self):
        self.p.grade({"id":1,"score":30});self.p.grade({"id":2,"score":30})
        with patch("app.bulk_traffic",side_effect=RuntimeError("failure")) as call:
            self.p.seo({"login":"u","password":"p","budget":"0.1","consent":True,"market":"US"});self.wait()
            self.assertEqual(call.call_count,1)
        self.assertEqual(self.p.rows[1]["seo_status"],"unknown")
        self.assertTrue(self.p.state()["uncertain"])
    def test_missing_domain_unknown(self):
        self.p.grade({"id":1,"score":30})
        with patch("app.bulk_traffic",return_value=({},Decimal("0.01212"))):
            self.p.seo({"login":"u","password":"p","budget":"0.1","consent":True,"market":"US"});self.wait()
        self.assertEqual(self.p.rows[1]["seo_status"],"unknown")
    def test_demo_export_subset(self):
        self.p.grade({"id":1,"score":30})
        self.assertEqual(self.p.state(kind="candidate")["filtered"],1)
        self.assertEqual(self.p.state()["estimate"],"0.01212")
if __name__=="__main__": unittest.main()
