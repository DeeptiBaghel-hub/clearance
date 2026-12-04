"""Browser end-to-end journey: the real React app against the real API (only the LLM is scripted).

Start the stack, then run this file (needs: pip install playwright && playwright install chromium):

    cd backend  && uvicorn e2e_server:app --app-dir tests --port 8000
    cd frontend && npm run build && npx vite preview --port 4174
    python e2e/journey.py
"""
import re
from playwright.sync_api import sync_playwright
BASE="http://localhost:4174"; PW="demo-pass-2027"
results=[]
def check(name,cond): results.append(bool(cond)); print("PASS" if cond else "FAIL", name)

def sign_in(pg, name):
    pg.goto(BASE); pg.wait_for_selector(".auth-form")
    pg.click(f".demo button:has-text('{name}')")
    pg.click(".auth-form .btn"); pg.wait_for_selector(".topbar")

def ask(pg, text=None, example=None):
    if example: pg.click(f".examples button:has-text('{example}')")
    else: pg.fill("#q", text); pg.press("#q","Enter")
    pg.wait_for_selector(".turn:last-of-type .answer", timeout=15000)

def sign_out(pg):
    pg.click("text=Sign out"); pg.wait_for_selector(".auth-form")

with sync_playwright() as p:
    b=p.chromium.launch()
    ctx=b.new_context(viewport={"width":1280,"height":900}, color_scheme="light"); pg=ctx.new_page()

    # ---- sign-in screen ----
    pg.goto(BASE); pg.wait_for_selector(".auth-form")
    check("sign-in screen lists demo accounts", pg.locator(".demo li").count()==5)
    pg.screenshot(path="/tmp/cshots/login.png")
    pg.fill("#email","alice@acme.test"); pg.fill("#password","wrong-password"); pg.click(".auth-form .btn")
    pg.wait_for_selector(".form-error"); check("wrong password shows a clear error", "Incorrect email or password" in pg.inner_text(".form-error"))

    # ---- Alice: employee at Acme ----
    sign_in(pg,"Alice")
    rail=pg.inner_text(".clearance")
    check("clearance panel: Acme · Employee", "Acme · Employee" in rail)
    check("clearance panel: General+Engineering allowed, HR+Finance no access",
          pg.locator(".depts li.ok").count()==2 and pg.locator(".depts li.no").count()==2 and "HR" in pg.locator(".depts li.no").first.inner_text()+pg.locator(".depts li.no").nth(1).inner_text())
    check("no Audit log link for a non-admin", pg.locator("nav >> text=Audit log").count()==0)
    pg.screenshot(path="/tmp/cshots/empty_alice.png")

    ask(pg, example="How many days of paid time off")
    steps=[s.inner_text() for s in pg.locator(".turn:last-of-type .trace-step .trace-label").all()]
    check(f"agent trace streamed: {steps}", steps==["Understand the question","Search your documents","Check relevance","Write the answer","Fact-check the answer"])
    ans=pg.inner_text(".turn:last-of-type .answer-text")
    check("answer is correct and cited", "24 days" in ans and pg.locator(".cite").count()==1)
    check("source card names the policy and its department", "Paid Time Off Policy" in pg.inner_text(".sources") and "General" in pg.inner_text(".sources"))
    pg.click(".cite"); check("clicking a citation highlights its source", pg.locator(".sources li.on").count()==1)
    pg.screenshot(path="/tmp/cshots/answered_alice.png", full_page=True)

    # ---- the permission boundary: same app, restricted question ----
    ask(pg, text="What is the CEO's base salary?")
    last=pg.locator(".turn").last
    labels=[s.inner_text() for s in last.locator(".trace-label").all()]
    check(f"refusal path shows the rewrite loop then gives up: {labels}", labels.count("Rewrite the search")==2 and labels[-1]=="Nothing found")
    check("answer is the generic refusal", "couldn't find this in the documents you have access to" in last.inner_text())
    page_text=pg.inner_text("body")
    check("no restricted figure anywhere on the page (410,000 / 380,000)", "410,000" not in page_text and "380,000" not in page_text)
    pg.screenshot(path="/tmp/cshots/refused_alice.png", full_page=True)

    check("non-admin opening #/audit is kept on the chat page", (pg.goto(BASE+"/#/audit"), pg.wait_for_timeout(400), pg.locator(".ask-input").count()==1 and pg.locator(".audit").count()==0)[2])

    # ---- Hannah (HR) can read what Alice can't ----
    sign_out(pg); sign_in(pg,"Hannah")
    check("HR sees HR allowed", "Allowed" in pg.locator(".depts li").nth(2).inner_text())
    ask(pg, example="salary range for level L4")
    check("HR gets the confidential salary answer", "120,000" in pg.inner_text(".turn:last-of-type .answer-text"))

    # ---- tenants: Globex employee, same question as Alice ----
    sign_out(pg); sign_in(pg,"Gary")
    ask(pg, text="How many days of paid time off do I get?")
    t=pg.inner_text(".turn:last-of-type .answer-text")
    check("Globex employee gets Globex's number (18, not Acme's 24)", "18 days" in t and "24 days" not in t)
    check("rail shows Globex", "Globex · Employee" in pg.inner_text(".clearance"))

    # ---- Ada (Acme admin): audit log, tenant-scoped ----
    sign_out(pg); sign_in(pg,"Ada")
    check("admin sees the Audit log link", pg.locator("nav >> text=Audit log").count()==1)
    pg.click("nav >> text=Audit log"); pg.wait_for_selector(".audit table")
    rows=pg.inner_text(".audit table")
    check("audit lists Acme users' questions (Alice, Hannah)", "alice@acme.test" in rows and "hannah@acme.test" in rows)
    check("audit does NOT list Globex's Gary", "gary@globex.test" not in rows and "18 days" not in rows)
    refusal_row=pg.locator("tr", has_text="CEO's base salary")
    check("audit marks the refused question 'Nothing found'", "Nothing found" in refusal_row.inner_text())
    refusal_row.locator("summary").click()
    detail=refusal_row.inner_text()
    check("audit detail shows what Alice was cleared for and that nothing matched", "General, Engineering" in detail and "Search 1" in detail and "Search 3" in detail)
    check("audit never records restricted documents as retrieved for Alice", "Salary Bands" not in detail)
    pg.screenshot(path="/tmp/cshots/audit.png", full_page=True)

    # ---- dark mode + mobile ----
    sign_out(pg); sign_in(pg,"Alice"); ask(pg, example="Can I deploy to production on a Friday")
    check("deployment answer from Engineering", "Friday" in pg.inner_text(".turn:last-of-type .answer-text"))
    pg.click("text=Dark mode"); pg.wait_for_timeout(200)
    check("dark mode applies", pg.evaluate("document.documentElement.dataset.theme")=="dark")
    pg.screenshot(path="/tmp/cshots/answered_dark.png", full_page=True)
    ctx.close()

    m=b.new_context(viewport={"width":390,"height":844}); mp=m.new_page(); sign_in(mp,"Alice")
    ask(mp, example="How many days of paid time off"); mp.screenshot(path="/tmp/cshots/mobile.png", full_page=True)
    check("no horizontal scroll on mobile", mp.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1"))
    m.close(); b.close()
print(f"\n{sum(results)} passed, {len(results)-sum(results)} failed")
