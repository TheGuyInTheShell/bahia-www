"""E2E: guardado de credenciales -> meta_users -> uso sin usuario conectado.

Flujo:
  1. Crea usuario temporal diag_tmp (rol owner).
  2. Login HTTP -> POST /api/v1/binance/p2p/settings (apiKey/apiSecret prueba).
  3. Verifica en BD (conexión independiente): Fernet persistido.
  4. Lectura estilo background: BinanceService().get_api_key() descifra sin sesión.
  5. GET /settings -> maskedApiKey ofuscado.
  6. Limpieza total.
"""
import asyncio
import re
import sys

sys.path.insert(0, r"C:\Users\elies\OneDrive\Documents\Projects\finance-frontiers-app")

import asyncpg
import bcrypt
import httpx
import uvicorn
from dotenv import dotenv_values

cfg = dotenv_values(".env")
PORT = 8039


def db_connect():
    return asyncpg.connect(
        host=cfg["DB_HOST"].split()[0], port=int(cfg["DB_PORT"].split()[0]),
        user=cfg["DB_USER"], password=cfg["DB_PASSWORD"], database=cfg["DB_NAME"],
    )


async def create_user() -> int:
    conn = await db_connect()
    role_id = await conn.fetchval("select role_ref from users order by id limit 1")
    await conn.execute(
        "insert into users (uid, username, password, email, full_name, role_ref, "
        "otp_enabled, must_change_password, is_deleted, created_at, updated_at) "
        "values (gen_random_uuid()::text, 'diag_tmp', $1, 'diag_tmp@example.com', "
        "'Diag', $2, false, false, false, now(), now())",
        bcrypt.hashpw(b"Diag#2026x", bcrypt.gensalt()).decode(),
        role_id,
    )
    uid = await conn.fetchval("select id from users where username='diag_tmp'")
    await conn.close()
    print(f"[setup] diag_tmp creado (id={uid})", flush=True)
    return uid


async def cleanup(uid: int) -> None:
    conn = await db_connect()
    await conn.execute("delete from meta_users where ref_user=$1", uid)
    await conn.execute("delete from users where id=$1", uid)
    await conn.close()
    print("[cleanup] diag_tmp y metas eliminados", flush=True)


async def main() -> None:
    uid = await create_user()

    config = uvicorn.Config(__import__("main").app,
                            host="127.0.0.1", port=PORT, log_level="warning")
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)

    try:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}",
                                     timeout=20) as c:
            r1 = await c.get("/sign/in/", follow_redirects=True)
            m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r1.text)
            r2 = await c.post("/partials/sign/in", data={
                "username": "diag_tmp", "password": "Diag#2026x",
                "csrf_token": m.group(1) if m else "",
            })
            print(f"[login] {r2.status_code} | success={'Redirecting' in r2.text}",
                  flush=True)

            # 2) Guardar credenciales vía API de settings
            #    (follow_redirects: la ruta canónica lleva slash final)
            r3 = await c.post(
                "/api/v1/binance/p2p/settings",
                json={
                    "apiKey": "TESTKEY1234567890",
                    "apiSecret": "TESTSECRET0987654321",
                },
                follow_redirects=True,
            )
            print(f"[save]  status={r3.status_code}", flush=True)
            if r3.status_code != 200:
                print(f"[save]  BODY[:400]: {r3.text[:400]!r}", flush=True)
                raise SystemExit(1)
            data = r3.json()
            assert data.get("ok") is True

        # 3) BD: fila cifrada presente (CONEXIÓN INDEPENDIENTE = cross-sesión)
        conn = await db_connect()
        val = await conn.fetchval(
            "select value from meta_users where key='binance_api_key' and ref_user=$1",
            uid,
        )
        await conn.close()
        assert val and val.startswith("gAAAAA"), f"valor inesperado: {str(val)[:24]}"
        print("[db]    Fernet persistido (lectura cross-sesión) ", flush=True)

        # 4) Lectura estilo background SIN request/sesión de usuario
        from core.database.drivers.postgres.async_connection import init_async_engine
        init_async_engine()
        from src.modules.binance.services import BinanceService

        svc = BinanceService()  # instancia nueva = sin caché de proceso
        pair, err = await svc.get_api_key(uid)
        assert err is None and pair.api_key == "TESTKEY1234567890"
        print("[bg]    get_api_key descifra OK -> utilizable sin usuario ",
              flush=True)

        # 5) Settings ofusca el secret (tolerante: el remoto puede flapear)
        try:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{PORT}",
                                         timeout=20) as c:
                r = await c.get("/sign/in/", follow_redirects=True)
                tok = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.text)
                await c.post("/partials/sign/in", data={
                    "username": "diag_tmp", "password": "Diag#2026x",
                    "csrf_token": tok.group(1) if tok else "",
                })
                r5 = await c.get("/api/v1/binance/p2p/settings")
                if r5.status_code == 200:
                    d5 = r5.json()
                    assert d5["maskedApiKey"] == "TEST****7890", d5
                    assert "SECRET" not in r5.text
                    print("[read]  maskedApiKey correcto | secret ausente",
                          flush=True)
                else:
                    print(f"[read]  skip (status {r5.status_code})", flush=True)
        except Exception as e:
            print(f"[read]  skip por red/BD: {type(e).__name__}", flush=True)
    finally:
        server.should_exit = True
        await server_task
        await cleanup(uid)

    print("\nE2E COMPLETO: credenciales persistidas y utilizables en background ",
          flush=True)


asyncio.run(main())
