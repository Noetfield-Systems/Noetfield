#!/usr/bin/env python3
"""Create the isolated Railway-only Platform API origin DNS records in Cloudflare.

This does not change platform.noetfield.com or any Cloudflare Worker route.
Existing records with different values are deliberately not overwritten.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

ZONE_ID = "456aeba6b1a37d1fadbf6443cb929468"
BASE = f"https://api.cloudflare.com/client/v4/zones/{ZONE_ID}/dns_records"
TOKEN = (
    os.environ.get("CF_NOETFIELD_API_TOKEN", "").strip()
    or os.environ.get("CF_API_TOKEN", "").strip()
    or os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
)