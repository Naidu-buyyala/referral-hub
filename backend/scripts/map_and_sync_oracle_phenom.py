import asyncio
import os
import sys
from urllib.parse import urlparse

BACKEND_DIR = r"c:\Users\buyya\OneDrive\Documents\Desktop\referhub\referral-hub\backend"
sys.path.insert(0, BACKEND_DIR)
os.chdir(BACKEND_DIR)

import httpx
from sqlalchemy import select
from app.db.session import AsyncSessionLocal
from app.models.job import Company
from app.services.ats_sync_service import detect_ats_from_url, sync_company_jobs


async def probe_phenom(client: httpx.AsyncClient, sem: asyncio.Semaphore, cid, name: str, url: str):
    parsed = urlparse(url if "://" in url else f"https://{url}")
    host = (parsed.netloc or "").strip().lower()
    if not host:
        return None
    endpoint = f"https://{host}/widgets"
    payload = {
        "lang": "en_global",
        "deviceType": "desktop",
        "country": "global",
        "pageName": "search-results",
        "ddoKey": "refineSearch",
        "from": 0,
        "jobs": True,
        "counts": False,
        "size": 1,
        "siteType": "external",
        "keywords": "india",
        "global": True,
        "selected_fields": {"country": ["India"]},
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Origin": f"https://{host}",
        "Referer": f"https://{host}/global/en/search-results",
    }
    async with sem:
        try:
            r = await client.post(endpoint, json=payload, headers=headers)
            if r.status_code == 200 and "application/json" in (r.headers.get("content-type") or ""):
                data = r.json()
                if isinstance(data, dict) and "refineSearch" in data:
                    hits = (data.get("refineSearch") or {}).get("totalHits") or 0
                    return (cid, name, host, int(hits))
        except Exception:
            pass
    return None


async def main() -> None:
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(Company)
                .where(
                    Company.is_active.is_(True),
                    Company.ats_type == "ai_scout",
                )
            )
        ).scalars().all()

        oracle_companies = []
        probe_candidates = []
        for c in rows:
            url = (c.career_portal_url or "").strip()
            a_type, a_slug = detect_ats_from_url(url)
            if a_type == "oracle_hcm" and a_slug:
                c.ats_type = "oracle_hcm"
                c.ats_slug = a_slug
                oracle_companies.append(c)
            elif "careers.abb" in url.lower() or "global.abb" in url.lower():
                c.ats_type = "phenom"
                c.ats_slug = "careers.abb"
            elif url and "eightfold" not in url.lower() and "turbohire" not in url.lower():
                probe_candidates.append((c.id, c.name, url))

        await session.commit()
        print(f"Mapped {len(oracle_companies)} Oracle Cloud HCM companies + ABB (phenom).")

    # Probe remaining ai_scout hosts for Phenom /widgets endpoint
    sem = asyncio.Semaphore(25)
    found_phenom = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=5.0, write=3.0, pool=5.0), follow_redirects=True) as client:
        tasks = [probe_phenom(client, sem, cid, name, url) for cid, name, url in probe_candidates]
        results = await asyncio.gather(*tasks)
        for res in results:
            if res is not None:
                found_phenom.append(res)

    print(f"Discovered {len(found_phenom)} additional Phenom People career sites:")
    for cid, name, host, hits in found_phenom:
        print(f"  - {name}: {host} (India hits ~ {hits})")

    if found_phenom:
        async with AsyncSessionLocal() as session:
            id_map = {cid: host for cid, _, host, _ in found_phenom}
            db_rows = (await session.execute(select(Company).where(Company.id.in_(list(id_map.keys()))))).scalars().all()
            for c in db_rows:
                c.ats_type = "phenom"
                c.ats_slug = id_map[c.id]
            await session.commit()

    # Now sync all oracle_hcm and phenom companies!
    async with AsyncSessionLocal() as session:
        targets = (
            await session.execute(
                select(Company)
                .where(Company.is_active.is_(True), Company.ats_type.in_(["oracle_hcm", "phenom"]))
                .order_by(Company.name)
            )
        ).scalars().all()
        target_ids = [c.id for c in targets]

    print(f"\nSyncing {len(target_ids)} Oracle Cloud HCM + Phenom companies...")
    succeeded = 0
    failed = 0
    total_added = 0
    total_active = 0
    top_wins = []

    sync_sem = asyncio.Semaphore(10)

    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=5.0, read=15.0, write=5.0, pool=10.0), follow_redirects=True) as client:
        async def _sync_one(cid):
            async with sync_sem:
                async with AsyncSessionLocal() as s:
                    c = await s.get(Company, cid)
                    if not c:
                        return None
                    try:
                        res = await asyncio.wait_for(sync_company_jobs(c, s, client=client, limit=250), timeout=35.0)
                        return (c.name, c.ats_type, res.last_sync_status, res.jobs_added, res.active_jobs_count, res.last_sync_message)
                    except Exception as e:
                        return (c.name, c.ats_type, "error", 0, 0, str(e)[:120])

        results = await asyncio.gather(*[_sync_one(cid) for cid in target_ids])

    for item in results:
        if not item:
            continue
        name, ats, st, added, active, msg = item
        if st == "success":
            succeeded += 1
            total_added += added
            total_active += active
            top_wins.append((active, name, ats, added))
        elif st == "partial":
            pass
        else:
            failed += 1

    top_wins.sort(reverse=True)
    print(f"\nDONE! Succeeded (with India jobs): {succeeded}, Failed: {failed}, Jobs added: {total_added}, Total active across these: {total_active}")
    print("\nTop 20 newly synced enterprises:")
    for active, name, ats, added in top_wins[:20]:
        print(f"  {active:4d} jobs | +{added:3d} new | {ats:10s} | {name}")


if __name__ == "__main__":
    asyncio.run(main())
