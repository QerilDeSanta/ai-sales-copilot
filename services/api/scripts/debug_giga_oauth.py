import asyncio
import base64
import sys

sys.path.insert(0, r"C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api")

from gigachat import GigaChat
from app.core.keys import gigachat_config

cfg = gigachat_config()
basic = base64.b64encode(f"{cfg['client_id']}:{cfg['client_secret']}".encode()).decode()


async def main():
    import httpx
    # raw call to see the REAL error body the SDK hides
    try:
        r = httpx.post(
            cfg["auth_url"],
            headers={
                "Authorization": f"Basic {basic}",
                "RqUID": "0198f3c0-1111-7111-8111-111111111111",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={"scope": cfg["scope"]},
            verify=False,
            timeout=30,
        )
        print("raw status:", r.status_code)
        print("raw body:", r.text[:800])
        print("resp headers:", dict(list(r.headers.items())[:6]))
    except Exception as e2:
        print("raw call failed:", repr(e2)[:400])

    # alternative credentials interpretation: RAW key (already base64 in cabinet)
    try:
        r2 = httpx.post(
            cfg["auth_url"],
            headers={
                "Authorization": f"Basic {cfg['client_id']}:{''}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={"scope": cfg["scope"]},
            verify=False,
            timeout=30,
        )
        print("alt status:", r2.status_code, r2.text[:200])
    except Exception as e3:
        print("alt call failed:", repr(e3)[:200])


asyncio.run(main())
