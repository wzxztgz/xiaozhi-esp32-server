"""腾讯 MPS ETE 的 TC3-HMAC-SHA256 URL 签名。

算法与 tencent-ete-demo/server.js 的 buildEteUrl 一致：方法 post，service mps，
签名放在 query 的 signature 上，密钥不出服务端。
"""

import hashlib
import hmac
from urllib.parse import quote


def _hmac_sha256(key: bytes, message: str) -> bytes:
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()


def _sha256_hex(message: str) -> str:
    return hashlib.sha256(message.encode("utf-8")).hexdigest()


def _encode(value: str) -> str:
    # 对齐 JS encodeURIComponent：不编码 A-Z a-z 0-9 - _ . ! ~ * ' ( )
    return quote(str(value), safe="-_.!~*'()")


def build_ete_url(
    app_id: str,
    secret_id: str,
    secret_key: str,
    host: str,
    model: str,
    timeout_sec: int,
    now: int,
    nonce: str,
) -> str:
    path = f"/ete/v1/{app_id}"
    params = {
        "model": model,
        "secretId": secret_id,
        "timeStamp": str(now),
        "expired": str(now + 600),
        "nonce": str(nonce),
        "timeoutSec": str(timeout_sec),
    }
    canonical_qs = "&".join(
        f"{key}={_encode(params[key])}" for key in sorted(params)
    )
    canonical_request = "\n".join(
        [
            "post",
            path,
            canonical_qs,
            "content-type:application/json; charset=utf-8",
            f"host:{host}",
            "",
            "content-type;host",
            "",
        ]
    )
    date = _utc_date(now)
    credential_scope = f"{date}/mps/tc3_request"
    string_to_sign = "\n".join(
        [
            "TC3-HMAC-SHA256",
            str(now),
            credential_scope,
            _sha256_hex(canonical_request),
        ]
    )
    signing_key = _hmac_sha256(
        _hmac_sha256(_hmac_sha256(("TC3" + secret_key).encode("utf-8"), date), "mps"),
        "tc3_request",
    )
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"wss://{host}{path}?{canonical_qs}&signature={signature}"


def _utc_date(now: int) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%d")
