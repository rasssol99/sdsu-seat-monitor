"""Read public SDSU class #10918; publish a result only if verified."""
import asyncio, json, re, sys
from datetime import datetime, timezone
from pathlib import Path
from playwright.async_api import async_playwright

START = "https://www.sdsu.edu/schedule"
DETAIL = "https://cmsweb.cms.sdsu.edu/psc/CSDPRD/EMPLOYEE/SA/c/SSR_STUDENT_FL.SSR_CRSE_INFO_FL.GBL?Page=SSR_CRSE_INFO_FL&Action=U&CRSE_ID=042401&CRSE_OFFER_NBR=1&STRM=2273&INSTITUTION=SDCMP&ACAD_CAREER=UGRD&CLASS_NBR=10918&SEC=01&pts_Portal=EMPLOYEE&pts_PortalHostNode=SA&pts_Market=GBL"
WRAP = "https://cmsweb.cms.sdsu.edu/psc/CSDPRD_1/EMPLOYEE/SA/c/SSR_STUDENT_FL.SSR_MD_SP_FL.GBL?Action=U&MD=Y&GMenu=SSR_STUDENT_FL&GComp=SSR_START_PAGE_FL&GPage=SSR_START_PAGE_FL&scname=CS_SSR_MANAGE_CLASSES_NAV&Page=SSR_CS_WRAP_FL&Action=U&CRSE_ID=042401&CRSE_OFFER_NBR=1&STRM=2273&INSTITUTION=SDCMP&ACAD_CAREER=UGRD&CLASS_NBR=10918&SEC=01&pts_Portal=EMPLOYEE&pts_PortalHostNode=SA&pts_Market=GBL"
OUT = Path("latest.json")
NOW = datetime.now(timezone.utc).isoformat()
PAT = re.compile(r"Open\s+Seats\s*[:\-]?\s*(\d+)\s*of\s*(\d+)", re.I)

async def frame_texts(page):
    result = []
    for frame in page.frames:
        try:
            result.append((frame, await frame.locator("body").inner_text(timeout=2500)))
        except Exception:
            pass
    return result

async def inspect(page, seconds=15):
    for _ in range(seconds):
        for frame, raw in await frame_texts(page):
            t = re.sub(r"\s+", " ", raw)
            matches = list(PAT.finditer(t))
            # Require a single seat label and exact class identity in the same rendered frame.
            if len(matches) != 1 or not re.search(r"\b10918\b", t) or not re.search(r"\bMohsen\s+Hosseini\b|\bHosseini\s*,?\s+Mohsen\b", t, re.I) or not re.search(r"\bE\s*E\s*101\b", t, re.I):
                continue
            if not (re.search(r"Spring\s+2027", t, re.I) or ("STRM=2273" in frame.url or "STRM=2273" in page.url)):
                continue
            a, c = map(int, matches[0].groups())
            if 0 <= a <= c and c > 0:
                return {"status":"verified","checked_at_utc":datetime.now(timezone.utc).isoformat(),"term":"Spring 2027","class_number":10918,"instructor":"Mohsen Hosseini","available":a,"capacity":c,"open_status":"open" if a else "full","observed_text":matches[0].group(0),"source_url":page.url}
        await asyncio.sleep(1)
    return None

async def click_text(page, pattern):
    for frame in page.frames:
        for loc in (frame.get_by_role("link", name=pattern), frame.get_by_role("button", name=pattern), frame.get_by_text(pattern, exact=True)):
            try:
                if await loc.count() and await loc.first.is_visible():
                    await loc.first.click(timeout=4000)
                    await asyncio.sleep(2)
                    return True
            except Exception:
                pass
    return False

async def select_option(page, pattern):
    for frame in page.frames:
        for select in await frame.locator("select").all():
            try:
                for opt in await select.locator("option").all():
                    label = (await opt.inner_text()).strip()
                    if pattern.search(label):
                        await select.select_option(label=label, timeout=3000)
                        await asyncio.sleep(2)
                        return True
            except Exception:
                pass
    return await click_text(page, pattern)

async def search_portal(page):
    await select_option(page, re.compile(r"Spring\s+2027", re.I))
    await select_option(page, re.compile(r"^San Diego(?:\s*\(SDSU\))?(?: State University)?$", re.I))
    for frame in page.frames:
        locs = [frame.get_by_role("textbox", name=re.compile(r"class number|search|keyword", re.I)), frame.locator("input[placeholder*='Search' i]"), frame.locator("input[type=search]"), frame.locator("input[type=text]:visible")]
        for loc in locs:
            try:
                if not await loc.count():
                    continue
                field = loc.first
                if not await field.is_visible():
                    continue
                await field.fill("10918")
                if not await click_text(page, re.compile(r"^Search$|^Search Classes$|^Search Class Schedule$", re.I)):
                    await field.press("Enter")
                await asyncio.sleep(4)
                await click_text(page, re.compile(r"^10918$|^E\s*E\s*101(?:\s.*)?$", re.I))
                found = await inspect(page, 7)
                if found:
                    return found
                break
            except Exception:
                pass
    return None

async def run():
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context()
        page = await ctx.new_page()
        try:
            # Warm up the normal public browser session before opening class details.
            await page.goto(START, wait_until="domcontentloaded", timeout=45000)
            await asyncio.sleep(4)
            found = await search_portal(page)
            if found:
                return found
            # Public detail links identified by the prior successful browser check.
            for url in (DETAIL, WRAP):
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=40000)
                    found = await inspect(page, 12)
                    if found:
                        return found
                except Exception as exc:
                    print(type(exc).__name__, file=sys.stderr)
            # Print only a short diagnostic, not cookies or private session information.
            for _, body in await frame_texts(page):
                print(re.sub(r"\s+", " ", body)[:600])
            raise RuntimeError("Rendered page did not contain a unique Open Seats label and matching class identity/term")
        finally:
            await browser.close()

def main():
    try:
        previous = json.loads(OUT.read_text()) if OUT.exists() else {}
    except Exception:
        previous = {}
    try:
        result = asyncio.run(run())
        prior = previous if previous.get("status") == "verified" else previous.get("last_verified")
        if prior and isinstance(prior.get("available"), int):
            result["change"] = result["available"] - prior["available"]
    except Exception as exc:
        prior = previous if previous.get("status") == "verified" else previous.get("last_verified")
        result = {"status":"unverified","checked_at_utc":datetime.now(timezone.utc).isoformat(),"class_number":10918,"error":str(exc)[:400]}
        if prior:
            result["last_verified"] = prior
    OUT.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    # The workflow commits errors too so stale readings are never mistaken for live data.

if __name__ == "__main__":
    main()
