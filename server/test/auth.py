"""Password hash and session id as the ORIGINAL Python code makes and checks them. JSON in, JSON out."""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.api import security

q = json.load(sys.stdin)
json.dump({"hash": security.hash_password(q["password"]), "verified": security.verify_password(q["password"], q["nodeHash"]),
           "tokenId": security.token_id(q["token"])}, sys.stdout)
