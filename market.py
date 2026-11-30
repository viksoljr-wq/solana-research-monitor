from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from settings import (console, DEX, MAX_CANDIDATES, MIN_LIQUIDITY_USD, MIN_VOLUME_24H_USD)


_retry_at = {}


def get_json(client, url, **kwargs):
    host = urlsplit(url).netloc
    if time.monotonic() < _retry_at.get(host, 0):
        raise ValueError(f"{host} is rate limited; skipping this request")
    r = client.get(url, **kwargs)
    if r.status_code == 429:
        header = r.headers.get("Retry-After", "")
        try:
            delay = int(header)
        except ValueError:
            try:
                delay = parsedate_to_datetime(header).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError, OSError):
                delay = 60
        _retry_at[host] = time.monotonic() + max(1, delay)
    r.raise_for_status()
    return r.json()


def num(x):
    if isinstance(x, bool):
        return None
    try:
        value = float(x)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def mapping(value):
    return value if isinstance(value, dict) else {}

def get_token_safety(client, address):
    """Read public RugCheck data; never treat missing data as safe."""
    url = f"https://api.rugcheck.xyz/v1/tokens/{address}/report"

    try:
        report = get_json(client, url, timeout=20)
        if not isinstance(report, dict):
            raise ValueError("Unexpected report format")
    except Exception as exc:
        return {
            "safety_status": "UNKNOWN",
            "rugcheck_score": None,
            "rugcheck_normalized_score": None,
            "safety_risks": [],
            "safety_missing_checks": ["RugCheck report unavailable or invalid"],
            "mint_authority_status": "UNKNOWN",
            "freeze_authority_status": "UNKNOWN",
            "holder_top10_pct": None,
            "rugcheck_market_liquidity": None,
            "rugcheck_stable_liquidity": None,
            "rugcheck_reported_rugged": None,
            "safety_error": str(exc)[:160],
        }

    missing = []
    risk_names = []

    token = report.get("token")
    if not isinstance(token, dict):
        token = {}
        missing.append("Target token details unavailable")

    def authority_status(container, key):
        if key not in container:
            return "UNKNOWN"
        value = container[key]
        if value is None:
            return "PASS"
        if isinstance(value, str) and value.strip():
            return "FAIL"
        return "UNKNOWN"

    mint_status = authority_status(token, "mintAuthority")
    freeze_status = authority_status(token, "freezeAuthority")

    if mint_status == "UNKNOWN":
        missing.append("Mint authority not verified")
    elif mint_status == "FAIL":
        risk_names.append("Mint authority is present")

    if freeze_status == "UNKNOWN":
        missing.append("Freeze authority not verified")
    elif freeze_status == "FAIL":
        risk_names.append("Freeze authority is present")

    risks = report.get("risks")
    if isinstance(risks, list):
        for item in risks[:20]:
            if not isinstance(item, dict):
                missing.append("Some risk entries had an invalid format")
                continue
            name = str(item.get("name") or "Unnamed risk")
            severity = str(item.get("level") or "UNKNOWN")
            description = str(item.get("description") or "")
            entry = f"{name} (severity: {severity})"
            if description:
                entry += f": {description[:180]}"
            risk_names.append(entry)
    else:
        missing.append("Risk list unavailable or invalid")

    markets = report.get("markets")
    if not isinstance(markets, list) or not markets:
        missing.append("Market and LP details unavailable")

    market_liquidity = report.get("totalMarketLiquidity")
    stable_liquidity = report.get("totalStableLiquidity")

    def valid_nonnegative_number(value):
        return (
            isinstance(value, (int, float))
            and num(value) is not None
            and value >= 0
        )

    if not valid_nonnegative_number(market_liquidity):
        market_liquidity = None
        missing.append("Total market liquidity unavailable or invalid")

    if not valid_nonnegative_number(stable_liquidity):
        stable_liquidity = None
        missing.append("Stable liquidity unavailable or invalid")

    holders = report.get("topHolders")
    top10_pct = None

    if isinstance(holders, list) and holders:
        percentages = []
        for holder in holders[:10]:
            if not isinstance(holder, dict):
                percentages = []
                break
            pct = holder.get("pct")
            if not valid_nonnegative_number(pct) or pct > 100:
                percentages = []
                break
            percentages.append(float(pct))

        if percentages and round(sum(percentages), 4) <= 100:
            top10_pct = round(sum(percentages), 4)
        else:
            missing.append("Top-holder concentration could not be calculated")
    else:
        missing.append("Holder concentration unavailable")

    rugged = report.get("rugged")
    if not isinstance(rugged, bool):
        missing.append("Rugged status unavailable")
        rugged = None
    elif rugged:
        risk_names.append("RugCheck reports this token as rugged")

    return {
        "safety_status": "REVIEW",
        "rugcheck_score": report.get("score"),
        "rugcheck_normalized_score": report.get(
            "score_normalised", report.get("scoreNormalised")
        ),
        "safety_risks": risk_names,
        "safety_missing_checks": sorted(set(missing)),
        "mint_authority_status": mint_status,
        "freeze_authority_status": freeze_status,
        "holder_top10_pct": top10_pct,
        "rugcheck_market_liquidity": market_liquidity,
        "rugcheck_stable_liquidity": stable_liquidity,
        "rugcheck_reported_rugged": rugged,
    }


def discover_candidates(client):
    seen = {}
    available_endpoints = 0

    for endpoint in (
        f"{DEX}/token-profiles/latest/v1",
        f"{DEX}/token-boosts/latest/v1",
        f"{DEX}/token-boosts/top/v1",
    ):
        try:
            data = get_json(client, endpoint)
            if not isinstance(data, list):
                raise ValueError("Expected a list of token profiles or boosts")
        except Exception as e:
            console.print(f"Discovery endpoint warning: {e}", markup=False)
            continue

        available_endpoints += 1
        for item in data:
            if (
                isinstance(item, dict)
                and item.get("chainId") == "solana"
                and isinstance(item.get("tokenAddress"), str)
                and item["tokenAddress"].isalnum()
                and item["tokenAddress"].isascii()
            ):
                seen[item["tokenAddress"]] = item

    if not available_endpoints:
        raise ValueError("All token discovery endpoints failed.")

    results = []
    addresses = list(seen.keys())[:100]
    pair_failures = 0

    for address in addresses:
        try:
            pairs = get_json(
                client,
                f"{DEX}/token-pairs/v1/solana/{address}"
            )
        except Exception:
            pair_failures += 1
            continue

        if not isinstance(pairs, list):
            pair_failures += 1
            continue

        pairs = [
            p for p in pairs
            if isinstance(p, dict) and p.get("chainId") == "solana"
            and mapping(p.get("baseToken")).get("address") == address
        ]

        if not pairs:
            continue

        pairs.sort(
            key=lambda p: num(mapping(p.get("liquidity")).get("usd")) or 0,
            reverse=True,
        )
        p = pairs[0]

        liquidity = num(mapping(p.get("liquidity")).get("usd")) or 0
        volume = num(mapping(p.get("volume")).get("h24")) or 0

        if liquidity < MIN_LIQUIDITY_USD or volume < MIN_VOLUME_24H_USD:
            continue

        base = p.get("baseToken") or {}
        txns = mapping(mapping(p.get("txns")).get("h24"))
        def count(key):
            value = num(txns.get(key))
            return int(value) if value is not None and value >= 0 and value.is_integer() else None

        buys, sells = count("buys"), count("sells")
        total_txns = buys + sells if buys is not None and sells is not None else None

        changes = mapping(p.get("priceChange"))
        change_5m = num(changes.get("m5"))
        change_1h = num(changes.get("h1"))
        change_6h = num(changes.get("h6"))
        change_24h = num(changes.get("h24"))

        # Heuristic ranking score, not a probability of profit.

        liquidity_score = min(25.0, 25.0 * math.log10(
            max(liquidity, 1) / MIN_LIQUIDITY_USD
        ) / 2.0)
        volume_score = min(25.0, 25.0 * math.log10(
            max(volume, 1) / MIN_VOLUME_24H_USD
        ) / 2.0)
        activity_score = min(20.0, (total_txns or 0) / 50.0)

        momentum = 0.0
        if change_5m is not None:
            momentum += max(-5.0, min(5.0, change_5m)) * 0.5
        if change_1h is not None:
            momentum += max(-10.0, min(10.0, change_1h)) * 0.75
        if change_6h is not None:
            momentum += max(-20.0, min(20.0, change_6h)) * 0.25
        momentum_score = max(0.0, min(20.0, 10.0 + momentum))

        buy_balance_score = (
            10.0 * (buys / total_txns) if total_txns else 0.0
        )

        ranking_score = round(
            liquidity_score
            + volume_score
            + activity_score
            + momentum_score
            + buy_balance_score,
            2,
        )

        results.append({
            "chain": "solana",
            "name": base.get("name"),
            "symbol": base.get("symbol"),
            "token_address": address,
            "pair_address": p.get("pairAddress"),
            "price_usd": num(p.get("priceUsd")),
            "liquidity_usd": liquidity,
            "volume_24h_usd": volume,
            "buys_24h": buys,
            "sells_24h": sells,
            "transactions_24h": total_txns,
            "price_change_5m_pct": change_5m,
            "price_change_1h_pct": change_1h,
            "price_change_6h_pct": change_6h,
            "price_change_24h_pct": change_24h,
            "fdv_usd": num(p.get("fdv")),
            "pair_url": p.get("url"),
            "ranking_score": ranking_score,
            "ranking_note": (
                "Heuristic ranking only; not a safety rating or prediction."
            ),
            "snapshot_at_utc": datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            ),
        })

    if addresses and pair_failures == len(addresses):
        raise ValueError("All pair lookups failed.")
    if pair_failures:
        console.print(f"Pair data unavailable for {pair_failures} token(s).", style="yellow")
    results.sort(
        key=lambda x: x["ranking_score"],
        reverse=True,
    )

    selected = results[:MAX_CANDIDATES]

    # Request safety reports only for selected candidates.
    for candidate in selected:
        candidate.update(
            get_token_safety(client, candidate["token_address"])
        )

    return selected
