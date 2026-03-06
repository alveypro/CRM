import json
import urllib.request
from django.conf import settings


def send_webhook(url, payload):
    if not url:
        return False, "missing webhook url"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status < 400, f"status={resp.status}"
    except Exception as exc:
        return False, str(exc)


def format_template(template, context):
    if not template:
        return ""
    try:
        return template.format(**context)
    except Exception:
        return template


def send_notification(channel, target, message):
    if channel == "sms":
        return send_sms(target, message)
    if channel == "wecom":
        payload = {"to": target, "message": message}
        return send_webhook(settings.WECOM_WEBHOOK_URL, payload)
    return True, "system"

import base64
import hashlib
import hmac
import time
import urllib.parse


def _aliyun_sign(params, access_key_secret):
    sorted_params = sorted(params.items())
    canonicalized = urllib.parse.urlencode(sorted_params)
    string_to_sign = "GET&%2F&" + urllib.parse.quote(canonicalized, safe="")
    signature = hmac.new((access_key_secret + "&").encode("utf-8"), string_to_sign.encode("utf-8"), hashlib.sha1).digest()
    return base64.b64encode(signature).decode("utf-8")


def send_sms_aliyun(phone, message):
    if not (settings.ALIYUN_ACCESS_KEY_ID and settings.ALIYUN_ACCESS_KEY_SECRET and settings.ALIYUN_SMS_SIGN_NAME and settings.ALIYUN_SMS_TEMPLATE_CODE):
        return False, "missing aliyun config"
    params = {
        "AccessKeyId": settings.ALIYUN_ACCESS_KEY_ID,
        "Action": "SendSms",
        "Format": "JSON",
        "PhoneNumbers": phone,
        "RegionId": settings.ALIYUN_SMS_REGION,
        "SignName": settings.ALIYUN_SMS_SIGN_NAME,
        "TemplateCode": settings.ALIYUN_SMS_TEMPLATE_CODE,
        "TemplateParam": json.dumps({"code": message}),
        "Timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "Version": "2017-05-25",
        "SignatureMethod": "HMAC-SHA1",
        "SignatureNonce": str(int(time.time() * 1000)),
        "SignatureVersion": "1.0",
    }
    params["Signature"] = _aliyun_sign(params, settings.ALIYUN_ACCESS_KEY_SECRET)
    url = "https://dysmsapi.aliyuncs.com/?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status < 400, f"status={resp.status}"
    except Exception as exc:
        return False, str(exc)


def _tencent_sign(secret_key, date, service, payload):
    algorithm = "TC3-HMAC-SHA256"
    secret_date = hmac.new(("TC3" + secret_key).encode("utf-8"), date.encode("utf-8"), hashlib.sha256).digest()
    secret_service = hmac.new(secret_date, service.encode("utf-8"), hashlib.sha256).digest()
    secret_signing = hmac.new(secret_service, b"tc3_request", hashlib.sha256).digest()
    signature = hmac.new(secret_signing, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return algorithm, signature


def send_sms_tencent(phone, message):
    if not (settings.TENCENT_SECRET_ID and settings.TENCENT_SECRET_KEY and settings.TENCENT_SMS_SDK_APP_ID and settings.TENCENT_SMS_SIGN_NAME and settings.TENCENT_SMS_TEMPLATE_ID):
        return False, "missing tencent config"
    endpoint = "sms.tencentcloudapi.com"
    service = "sms"
    region = settings.TENCENT_SMS_REGION
    version = "2021-01-11"
    action = "SendSms"
    timestamp = int(time.time())
    date = time.strftime("%Y-%m-%d", time.gmtime(timestamp))

    payload = {
        "PhoneNumberSet": [phone],
        "SmsSdkAppId": settings.TENCENT_SMS_SDK_APP_ID,
        "SignName": settings.TENCENT_SMS_SIGN_NAME,
        "TemplateId": settings.TENCENT_SMS_TEMPLATE_ID,
        "TemplateParamSet": [message],
    }
    payload_str = json.dumps(payload)
    canonical_request = (
        "POST\n/\n\n"
        "content-type:application/json; charset=utf-8\n"
        f"host:{endpoint}\n\n"
        "content-type;host\n"
        f"{hashlib.sha256(payload_str.encode('utf-8')).hexdigest()}"
    )
    algorithm, signature = _tencent_sign(settings.TENCENT_SECRET_KEY, date, service, hashlib.sha256(canonical_request.encode("utf-8")).hexdigest())
    authorization = (
        f"{algorithm} Credential={settings.TENCENT_SECRET_ID}/{date}/{service}/tc3_request, "
        f"SignedHeaders=content-type;host, Signature={signature}"
    )

    headers = {
        "Authorization": authorization,
        "Content-Type": "application/json; charset=utf-8",
        "Host": endpoint,
        "X-TC-Action": action,
        "X-TC-Timestamp": str(timestamp),
        "X-TC-Version": version,
        "X-TC-Region": region,
    }
    req = urllib.request.Request(f"https://{endpoint}", data=payload_str.encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status < 400, f"status={resp.status}"
    except Exception as exc:
        return False, str(exc)


def send_sms(phone, message):
    if settings.SMS_WEBHOOK_URL:
        return send_webhook(settings.SMS_WEBHOOK_URL, {"to": phone, "message": message})
    if settings.SMS_PROVIDER == "aliyun":
        return send_sms_aliyun(phone, message)
    if settings.SMS_PROVIDER == "tencent":
        return send_sms_tencent(phone, message)
    return False, "no sms provider"
