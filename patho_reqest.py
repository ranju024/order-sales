import os
import time, requests
from flask import jsonify
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.getenv("BASE_URL")
CLIENT_ID = os.getenv("CLIENT_ID")
CLIENT_SECRET = os.getenv("CLIENT_SECRET")
USERNAME = os.getenv("USERNAME1")
PASSWORD = os.getenv("PASSWORD")

_token_cache = {"access_token": None, "expires_at": 0}

def get_access_token():
    now = time.time()
    if _token_cache["access_token"] and now < _token_cache["expires_at"] - 10:
        return _token_cache["access_token"]

    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/issue-token"
    payload = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "username": USERNAME,
        "password": PASSWORD,
        "grant_type": "password",
    }
    r = requests.post(url, json=payload, timeout=15)
    r.raise_for_status()
    data = r.json()

    _token_cache["access_token"] = data["access_token"]
    _token_cache["expires_at"] = now + int(data.get("expires_in", 3600))
    return _token_cache["access_token"]

# @app.get("/order/<consignment_id>/short-info")
def city_info():
    token = get_access_token()
    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/city-list"
    headers = {
    "Content-Type": "application/json",
    "charset": "UTF-8",
    "Authorization": f"Bearer {token}"
}

# Important: use json= instead of data= so requests sets the body correctly
    r = requests.get(url, headers=headers, timeout=15)

    print(r.status_code)
  
    # r = requests.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        return jsonify({"error": "Upstream error", "status_code": r.status_code, "body": safe_json(r)}), 502
    return r.json()
def zone_info(city_id):
    token = get_access_token()
    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/cities/{city_id}/zone-list"

    headers = {
    "Content-Type": "application/json",
    "charset": "UTF-8",
    "Authorization": f"Bearer {token}"
}
# Important: use json= instead of data= so requests sets the body correctly
    r = requests.get(url, headers=headers, timeout=15)
    # r = requests.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        return jsonify({"error": "Upstream error", "status_code": r.status_code, "body": safe_json(r)}), 502
    return r.json()
def merchant_info():
    token = get_access_token()
    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/stores"

    headers = {
    "Content-Type": "application/json",
    "charset": "UTF-8",
    "Authorization": f"Bearer {token}"
}

    
# Important: use json= instead of data= so requests sets the body correctly
    r = requests.get(url, headers=headers, timeout=15)

    print(r.status_code)
    print(r.text)
    # r = requests.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        return jsonify({"error": "Upstream error", "status_code": r.status_code, "body": safe_json(r)}), 502
    return r.text
def order_info(consignment_id):
    token = get_access_token()
    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/orders/{consignment_id}/info"
    headers = {
    "Content-Type": "application/json",
    "charset": "UTF-8",
    "Authorization": f"Bearer {token}"
}   
# Important: use json= instead of data= so requests sets the body correctly
    r = requests.get(url, headers=headers, timeout=15)

    print(r.status_code)
    print(r.text)
    # r = requests.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        return jsonify({"error": "Upstream error", "status_code": r.status_code, "body": safe_json(r)}), 502
    return r.json()

def create_order_from_pathao(params: dict):
    """
    params should be a dictionary with keys:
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
      - item_type (default 2 if not provided)
      - special_instruction (optional)
    """

    token = get_access_token()
    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/orders"

    headers = {
        "Content-Type": "application/json",
        "charset": "UTF-8",
        "Authorization": f"Bearer {token}"
    }

    data = {
        "store_id": params["store_id"],
        "recipient_name": params["recipient_name"],
        "recipient_phone": params["recipient_phone"],
        "recipient_address": params["recipient_address"],
        "recipient_city": params["recipient_city"],
        "recipient_zone": params["recipient_zone"],
        "delivery_type": params["delivery_type"],
        "item_type": params.get("item_type", 2),  # default to 2
        "special_instruction": params.get("special_instruction"),
        "item_quantity": params["item_quantity"],
        "item_weight": params["item_weight"],
        "item_description": params["item_description"],
        "amount_to_collect": params["amount_to_collect"]
    }

    # Important: use json= instead of data= so requests sets the body correctly
    r = requests.post(url, headers=headers, json=data, timeout=15)

    print(r.status_code)
    print(r.text)

    if r.status_code != 200:
        return jsonify({
            "error": "Upstream error",
            "status_code": r.status_code,
            "body": safe_json(r)
        }), 502

    return r.json()
def calculate_price(params: dict):
    """
    params should be a dictionary with keys:
      - merchant_store_id
      - city_id
      - zone_id
      - item_wt
      - delivery_type
    """

    token = get_access_token()
    url = f"{BASE_URL.rstrip('/')}/aladdin/api/v1/merchant/price-plan"

    headers = {
        "Content-Type": "application/json",
        "charset": "UTF-8",
        "Authorization": f"Bearer {token}"
    }

    data = {
        "store_id": params["merchant_store_id"],
        "item_type": 2,
        "delivery_type": params["delivery_type"],
        "item_weight": params["item_wt"],
        "recipient_city": params["city_id"],
        "recipient_zone": params["zone_id"]
    }

    # Important: use json= instead of data= so requests sets the body correctly
    r = requests.post(url, headers=headers, json=data, timeout=15)

    print(r.status_code)
    print(r.text)

    if r.status_code != 200:
        return {
            "type": "Upstream error",
            "status_code": r.status_code,
            "body": safe_json(r)
        }

    info = r.json()
    return info
    

def safe_json(r):
    try:
        return r.json()
    except ValueError:
        return r.text
if __name__ == "__main__":
    # info=create_order()
    # cid=info['data']['consignment_id']
    # print(order_info(cid))
    print(city_info())
    pass