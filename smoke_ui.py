"""Browser UI integration test using synthetic data only, no vendor API calls."""
import subprocess,sys,tempfile,time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import expect
from renderer import Capturer

def main():
    with tempfile.TemporaryDirectory() as tmp:
        p=subprocess.Popen([sys.executable,"app.py","--no-browser","--port","18767","--data-dir",tmp],stdout=subprocess.DEVNULL)
        try:
            for i in range(50):
                if p.poll() is not None: raise RuntimeError(f"Local app exited with {p.returncode}")
                try:
                    with urlopen("http://127.0.0.1:18767/health",timeout=1) as response:
                        if response.status==200:break
                except OSError:time.sleep(.2)
            else:raise RuntimeError("Server not ready")
            with Capturer() as cap:
                page=cap.browser.new_page(accept_downloads=True)
                errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto("http://127.0.0.1:18767/")
                page.locator("#file").set_input_files({"name":"test.csv","mimeType":"text/csv","buffer":b"website,name,city,state\nexample.com,Example,Austin,TX\nexample.org,Second,Dallas,TX"})
                page.locator("#import").click()
                page.get_by_text("example.com",exact=False).first.wait_for()
                page.locator('[data-id="1"]').click()
                page.locator("#manualScore").fill("20")
                page.locator("#manualIssues").fill("Small text")
                page.locator("#saveGrade").click()
                expect(page.locator("#mCandidate")).to_have_text("1",timeout=15000)
                page.locator("#filter").select_option("candidate")
                expect(page.locator("#rows tr")).to_have_count(1,timeout=15000)
                with page.expect_download() as download:page.locator("#exportCandidates").click()
                text=download.value.path().read_text(encoding="utf-8-sig")
                assert "example.com" in text and "example.org" not in text
                assert not errors,errors
                # Verify headless engine can produce a screenshot of a controlled fixture.
                fixture=cap.browser.new_page();fixture.set_content("<h1>NSC screenshot fixture</h1>")
                image=fixture.screenshot(type="jpeg");assert image[:2]==b"\xff\xd8" and len(image)>100
                print("Browser UI: import, manual grade, filter, qualified CSV and screenshot passed.")
        finally:
            p.terminate();p.wait(timeout=10)
if __name__=="__main__":main()
