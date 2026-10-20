"""Diagnóstico: ¿qué valor de `rows` acepta /sapi/v1/c2c/ads/search?

Prueba la matriz de valores contra Binance con las credenciales reales del
usuario 1 e imprime el código/resultado de cada intento.
"""
import asyncio
import sys

sys.path.insert(0, r"C:\Users\elies\OneDrive\Documents\Projects\finance-frontiers-app")

from core.database.drivers.postgres.async_connection import init_async_engine

init_async_engine()

from src.domain.schemas.binance.ads import AdSearchReq
from src.modules.binance.services import BinanceService
from src.domain.services.binance.p2p.api import C2CClient


async def main() -> None:
    svc = BinanceService()
    pair, err = await svc.get_api_key(1)
    if err or not pair:
        print("Sin credenciales para user 1 — guarda primero desde /binance/settings")
        return

    client = C2CClient(user_id=1)

    matrix = [
        ("rows=20", dict(page=1, rows=20)),
        ("rows=21", dict(page=1, rows=21)),
        ("rows=50", dict(page=1, rows=50)),
        ("sin page/rows", {}),
    ]
    for label, extra in matrix:
        try:
            _, err = await client.search_ads(
                AdSearchReq(asset="USDT", fiat="ARS", tradeType="SELL", **extra)
            )
            if err is None:
                print(f"[OK] {label:<16} OK")
            else:
                print(f"[FAIL] {label:<16} {err.code}: {str(err.message)[:60]}")
        except Exception as e:
            print(f"[EXC] {label:<16} {type(e).__name__}: {e}")

    await client.aclose()


asyncio.run(main())
