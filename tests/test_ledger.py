from datetime import datetime, timezone
from app.services.ledger_service import ZERO_HASH, entry_digest, merkle_layers, merkle_proof, verify_proof


def test_hash_is_canonical_and_tamper_evident():
    now=datetime(2026,12,2,tzinfo=timezone.utc)
    a=entry_digest(ZERO_HASH,{"b":2,"a":1},now)
    assert a==entry_digest(ZERO_HASH,{"a":1,"b":2},now)
    assert a!=entry_digest(ZERO_HASH,{"a":9,"b":2},now)


def test_five_entry_chain_and_merkle_proofs():
    now=datetime(2026,12,2,tzinfo=timezone.utc);prev=ZERO_HASH;hashes=[]
    for i in range(5):
        prev=entry_digest(prev,{"sequence":i+1,"card_slug":f"card-{i}"},now)
        hashes.append(prev)
    root=merkle_layers(hashes)[-1][0]
    for i,h in enumerate(hashes):assert verify_proof(h,merkle_proof(hashes,i),root)
    assert not verify_proof("f"*64,merkle_proof(hashes,2),root)
