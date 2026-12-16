"""VNPay PAY 2.1.0 signing and refund protocol helpers."""

import hmac
import os
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha512
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

from fastapi import HTTPException

VN_TIME = ZoneInfo("Asia/Ho_Chi_Minh")
PAY_URL = "https://sandbox.vnpayment.vn/paymentv2/vpcpay.html"
TRANSACTION_URL = "https://sandbox.vnpayment.vn/merchant_webapi/api/transaction"


@dataclass(frozen=True)
class Settings:
    tmn_code: str
    secret: str
    return_url: str


def settings() -> Settings:
    tmn_code = os.environ.get("VNPAY_TMN_CODE", "").strip()
    secret = os.environ.get("VNPAY_HASH_SECRET", "").strip()
    return_url = os.environ.get("VNPAY_RETURN_URL", "").strip()
    if not (len(tmn_code) == 8 and tmn_code.isalnum() and secret and return_url):
        raise HTTPException(503, "VNPay sandbox credentials or return URL are not configured")
    parsed = urlsplit(return_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password:
        raise HTTPException(503, "VNPay return URL is invalid")
    return Settings(tmn_code, secret, return_url)


def vnp_date(value: datetime) -> str:
    return value.astimezone(VN_TIME).strftime("%Y%m%d%H%M%S")


def sign(secret: str, data: str) -> str:
    return hmac.new(secret.encode("utf-8"), data.encode("utf-8"), sha512).hexdigest()


def canonical_query(params: dict[str, str]) -> str:
    return urlencode(sorted(params.items()))


def payment_url(config: Settings, txn_ref: str, amount_vnd: int, created: datetime,
                expires: datetime, ip_address: str) -> str:
    params = {
        "vnp_Amount": str(amount_vnd * 100), "vnp_Command": "pay", "vnp_CreateDate": vnp_date(created),
        "vnp_CurrCode": "VND", "vnp_ExpireDate": vnp_date(expires), "vnp_IpAddr": ip_address,
        "vnp_Locale": "vn", "vnp_OrderInfo": f"E-Market checkout {txn_ref}", "vnp_OrderType": "other",
        "vnp_ReturnUrl": config.return_url, "vnp_TmnCode": config.tmn_code,
        "vnp_TxnRef": txn_ref, "vnp_Version": "2.1.0",
    }
    query = canonical_query(params)
    return f"{PAY_URL}?{query}&vnp_SecureHash={sign(config.secret, query)}"


def verify_callback(config: Settings, params: dict[str, str]) -> bool:
    received = params.get("vnp_SecureHash", "")
    signed = {key: value for key, value in params.items()
              if key.startswith("vnp_") and key not in {"vnp_SecureHash", "vnp_SecureHashType"}}
    return len(received) == 128 and hmac.compare_digest(
        received.lower(), sign(config.secret, canonical_query(signed)))


REFUND_FIELDS = (
    "vnp_RequestId", "vnp_Version", "vnp_Command", "vnp_TmnCode", "vnp_TransactionType",
    "vnp_TxnRef", "vnp_Amount", "vnp_TransactionNo", "vnp_TransactionDate",
    "vnp_CreateBy", "vnp_CreateDate", "vnp_IpAddr", "vnp_OrderInfo",
)
REFUND_RESPONSE_FIELDS = (
    "vnp_ResponseId", "vnp_Command", "vnp_ResponseCode", "vnp_Message", "vnp_TmnCode",
    "vnp_TxnRef", "vnp_Amount", "vnp_BankCode", "vnp_PayDate", "vnp_TransactionNo",
    "vnp_TransactionType", "vnp_TransactionStatus", "vnp_OrderInfo",
)
QUERY_RESPONSE_FIELDS = REFUND_RESPONSE_FIELDS + ("vnp_PromotionCode", "vnp_PromotionAmount")
QUERY_FIELDS = (
    "vnp_RequestId", "vnp_Version", "vnp_Command", "vnp_TmnCode", "vnp_TxnRef",
    "vnp_TransactionDate", "vnp_CreateDate", "vnp_IpAddr", "vnp_OrderInfo",
)


def query_request(config: Settings, request_id: str, txn_ref: str, original_date: str,
                  created: datetime, ip_address: str) -> dict[str, str]:
    data = {
        "vnp_RequestId": request_id, "vnp_Version": "2.1.0", "vnp_Command": "querydr",
        "vnp_TmnCode": config.tmn_code, "vnp_TxnRef": txn_ref,
        "vnp_TransactionDate": original_date, "vnp_CreateDate": vnp_date(created),
        "vnp_IpAddr": ip_address, "vnp_OrderInfo": f"Query E-Market {txn_ref}",
    }
    data["vnp_SecureHash"] = sign(config.secret, "|".join(data[key] for key in QUERY_FIELDS))
    return data


def refund_request(config: Settings, request_id: str, txn_ref: str, amount_vnd: int,
                   original_transaction_no: str, original_date: str, *, full: bool,
                   actor: str, created: datetime, ip_address: str) -> dict[str, str]:
    data = {
        "vnp_RequestId": request_id, "vnp_Version": "2.1.0", "vnp_Command": "refund",
        "vnp_TmnCode": config.tmn_code, "vnp_TransactionType": "02" if full else "03",
        "vnp_TxnRef": txn_ref, "vnp_Amount": str(amount_vnd * 100),
        "vnp_TransactionNo": original_transaction_no,
        "vnp_TransactionDate": original_date, "vnp_CreateBy": actor,
        "vnp_CreateDate": vnp_date(created), "vnp_IpAddr": ip_address,
        "vnp_OrderInfo": f"Refund E-Market {request_id}",
    }
    data["vnp_SecureHash"] = sign(config.secret, "|".join(data[key] for key in REFUND_FIELDS))
    return data


def verify_refund_response(config: Settings, data: dict) -> bool:
    signature = data.get("vnp_SecureHash", "")
    if not isinstance(signature, str) or len(signature) != 128:
        return False
    values = [str(data.get(key) or "") for key in REFUND_RESPONSE_FIELDS]
    return hmac.compare_digest(signature.lower(), sign(config.secret, "|".join(values)))


def verify_query_response(config: Settings, data: dict) -> bool:
    signature = data.get("vnp_SecureHash", "")
    if not isinstance(signature, str) or len(signature) != 128:
        return False
    values = [str(data.get(key) or "") for key in QUERY_RESPONSE_FIELDS]
    return hmac.compare_digest(signature.lower(), sign(config.secret, "|".join(values)))
