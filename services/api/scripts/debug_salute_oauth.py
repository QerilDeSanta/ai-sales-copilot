import asyncio
import sys

sys.path.insert(0, r"C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api")

import httpx
import uuid

from app.core.keys import salute_config, auth_credentials_b64

cfg = salute_config()
print("scope:", cfg["scope"])
print("client_id set:", bool(cfg["client_id"]), "client_id len:", len(cfg["client_id"]))


async def main():
    basic = auth_credentials_b64(cfg["client_id"], cfg["client_secret"])
    import base64
    try:
        decoded = base64.b64decode(basic).decode()
        print("decoded starts with id:", decoded.split(":")[0] == cfg["client_id"])
    except Exception as e:
        print("decode fail:", e)

    async with httpx.AsyncClient(verify=False) as cl:
        r = await cl.post(
            cfg["oauth_url"],
            headers={
                "Authorization": f"Basic {basic}",
                "RqUID": str(uuid.uuid4()),
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            data={"scope": cfg["scope"]},
        )
        print("status:", r.status_code)
        print("body:", r.text[:500])


asyncio.run(main())
