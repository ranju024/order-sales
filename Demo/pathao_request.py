"""
Pathao Courier Sandbox API Service
-----------------------------------

This module:
- Handles OAuth token generation
- Communicates with Pathao Courier Sandbox API
- Returns standardized dictionary responses
- Does NOT depend on Flask

You should call these functions from your Flask routes or sales logic.
"""

import os
import time, requests
from dotenv import load_dotenv

# =========================
# LOAD ENV VARIABLES
# =========================

load_dotenv()

BASE_URL = "https://courier-api-sandbox.pathao.com"

CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
USERNAME = os.getenv("USERNAME1")
PASSWORD = os.getenv("PASSWORD")

if not CLIENT_ID or not CLIENT_SECRET:
    raise RuntimeError("Pathao credentials missing in .env file")


# =========================
# TOKEN CACHE
# =========================

_token_cache = {
    "access_token": None,
    "expires_at": 0,
}

# =========================
# INTERNAL HELPERS
# =========================

def _safe_json(response):
    """Safely parse JSON response."""
    try:
        return response.json()
    except ValueError:
        return response.text


def _get_access_token():
    """
    Fetch OAuth access token from Pathao.
    Uses caching to prevent unnecessary token calls.
    """
    now = time.time()

    # Use cached token if valid
    if (
        _token_cache["access_token"]
        and now < _token_cache["expires_at"] - 30
    ):
        return _token_cache["access_token"]

    url = f"{BASE_URL}/aladdin/api/v1/issue-token"

    payload = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "username": USERNAME,
        "password": PASSWORD,
        "grant_type": "password",
    }

    # IMPORTANT: OAuth token requires form-encoded (data=)
    response = requests.post(url, json=payload, timeout=15)

    if response.status_code != 200:
        raise RuntimeError(f"Token error: {_safe_json(response)}")

    data = response.json()

    _token_cache["access_token"] = data["access_token"]
    _token_cache["expires_at"] = now + int(data.get("expires_in", 3600))

    return _token_cache["access_token"]


def _auth_headers():
    """Return authenticated headers."""
    token = _get_access_token()
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _standard_response(response):
    """Standardized response format."""
    return {
        "ok": response.status_code == 200,
        "status_code": response.status_code,
        "data": _safe_json(response) if response.status_code == 200 else None,
        "error": None if response.status_code == 200 else _safe_json(response),
    }


# =========================
# PUBLIC API FUNCTIONS
# =========================

def city_info():
    """
    Get list of cities.
    """
    url = f"{BASE_URL}/aladdin/api/v1/city-list"
    r = requests.get(url, headers=_auth_headers(), timeout=15)
    return _standard_response(r)


def zone_info(city_id: int):
    """
    Get zone list under a city.
    """
    url = f"{BASE_URL}/aladdin/api/v1/cities/{city_id}/zone-list"
    r = requests.get(url, headers=_auth_headers(), timeout=15)
    return _standard_response(r)

def select_city_and_zone():
    """
    Interactive city & zone selector for Pathao.
    Returns:
        (city_id, zone_id)
    """

    # -------------------------
    # Fetch Cities
    # -------------------------
    city_resp = city_info()

    if not city_resp.get("ok"):
        print("❌ Failed to fetch cities.")
        print(city_resp)
        return None, None

    try:
        cities = city_resp["data"]["data"]["data"]
    except (KeyError, TypeError):
        print("❌ Unexpected city response format.")
        print(city_resp)
        return None, None

    if not cities:
        print("No cities found.")
        return None, None

    print("\nAvailable Cities:")
    for idx, city in enumerate(cities, start=1):
        print(f"{idx}) {city['city_name'].strip()} (ID: {city['city_id']})")

    # Select City
    while True:
        try:
            choice = int(input("Select City (number): "))
            if 1 <= choice <= len(cities):
                selected_city = cities[choice - 1]
                city_id = selected_city["city_id"]
                break
        except ValueError:
            pass
        print("Invalid selection. Try again.")

    # -------------------------
    # Fetch Zones
    # -------------------------
    zone_resp = zone_info(city_id)

    if not zone_resp.get("ok"):
        print("❌ Failed to fetch zones.")
        print(zone_resp)
        return None, None

    try:
        zones = zone_resp["data"]["data"]["data"]
    except (KeyError, TypeError):
        print("❌ Unexpected zone response format.")
        print(zone_resp)
        return None, None

    if not zones:
        print("No zones found for this city.")
        return None, None

    print("\nAvailable Zones:")
    for idx, zone in enumerate(zones, start=1):
        print(f"{idx}) {zone['zone_name']} (ID: {zone['zone_id']})")

    # Select Zone
    while True:
        try:
            choice = int(input("Select Zone (number): "))
            if 1 <= choice <= len(zones):
                selected_zone = zones[choice - 1]
                zone_id = selected_zone["zone_id"]
                break
        except ValueError:
            pass
        print("Invalid selection. Try again.")

    return city_id, zone_id

def merchant_info():
    """
    Get merchant store information.
    """
    url = f"{BASE_URL}/aladdin/api/v1/stores"
    r = requests.get(url, headers=_auth_headers(), timeout=15)
    return _standard_response(r)


def calculate_price(params: dict):
    """
    Calculate delivery price.

    Required keys in params:
        - merchant_store_id
        - city_id
        - zone_id
        - item_wt
        - delivery_type
    """
    url = f"{BASE_URL}/aladdin/api/v1/merchant/price-plan"

    payload = {
        "store_id": params["merchant_store_id"],
        "item_type": 2,  # 2 = parcel
        "delivery_type": params["delivery_type"],
        "item_weight": params["item_wt"],
        "recipient_city": params["city_id"],
        "recipient_zone": params["zone_id"],
    }

    r = requests.post(url, headers=_auth_headers(), json=payload, timeout=15)
    return _standard_response(r)


def create_pathao_order(params: dict):
    """
    Create Pathao courier order.

    Required keys:
        - store_id
        - recipient_name
        - recipient_phone
        - recipient_address
        - recipient_city
        - recipient_zone
        - delivery_type
        - item_weight
        - amount_to_collect
        - item_description
        - item_quantity

    Optional:
        - item_type (default 2)
        - special_instruction
    """

    url = f"{BASE_URL}/aladdin/api/v1/orders"

    payload = {
        "store_id": params["store_id"],
        "recipient_name": params["recipient_name"],
        "recipient_phone": params["recipient_phone"],
        "recipient_address": params["recipient_address"],
        "recipient_city": params["recipient_city"],
        "recipient_zone": params["recipient_zone"],
        "delivery_type": params["delivery_type"],
        "item_type": params.get("item_type", 2),
        "item_weight": params["item_weight"],
        "item_quantity": params["item_quantity"],
        "item_description": params["item_description"],
        "amount_to_collect": params["amount_to_collect"],
        "special_instruction": params.get("special_instruction"),
    }

    r = requests.post(url, headers=_auth_headers(), json=payload, timeout=15)
    return _standard_response(r)


def cancel_pathao_order(consignment_id: str):
    """
    Cancel Pathao order.
    """
    url = f"{BASE_URL}/aladdin/api/v1/orders/{consignment_id}/cancel"
    r = requests.post(url, headers=_auth_headers(), timeout=15)
    return _standard_response(r)


def order_info(consignment_id: str):
    """
    Get order tracking information.
    """
    url = f"{BASE_URL}/aladdin/api/v1/orders/{consignment_id}/info"
    r = requests.get(url, headers=_auth_headers(), timeout=15)
    return _standard_response(r)

if __name__ == "__main__":
    print("Testing Pathao Sandbox API...\n")

    print("---- CITY INFO ----")
    cities = city_info()
    print(cities)
    select_city_and_zone()
    print("\n---- MERCHANT INFO ----")
    merchants = merchant_info()
    print(merchants)
