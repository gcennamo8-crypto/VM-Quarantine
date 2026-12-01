#!/usr/bin/env python3

import json
import os
import shlex
import sys

credentials = json.load(sys.stdin)

credentials = {
    key.lower(): value
    for key, value in credentials.items()
}

auth_url = os.environ["OS_AUTH_URL"].rstrip("/")

if not auth_url.endswith("/v3"):
    auth_url += "/v3"

environment = {
    "OS_AUTH_URL": auth_url,
    "OS_AUTH_TYPE": "v3applicationcredential",
    "OS_IDENTITY_API_VERSION": "3",
    "OS_APPLICATION_CREDENTIAL_ID": credentials["id"],
    "OS_APPLICATION_CREDENTIAL_SECRET": credentials["secret"],
}

if os.environ.get("OS_REGION_NAME"):
    environment["OS_REGION_NAME"] = os.environ["OS_REGION_NAME"]

for key, value in environment.items():
    if not isinstance(value, str) or not value:
        raise ValueError("Credenziale non valida")

    print(f"export {key}={shlex.quote(value)}")
