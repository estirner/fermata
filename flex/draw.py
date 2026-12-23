"""The draw: turns one future value of a public random beacon into the order and the payloads.

usage: python3 flex/draw.py            writes flex/draw.json (after the round of rules.json has been published)

The beacon is drand's default chain (League of Entropy, https://api.drand.sh): a new value every 30 s that
nobody can know or choose in advance. rules.json names the round; it was committed before that round existed.
  order    the pool's names sorted by SHA-256(randomness || name)
  payload  the first 16 bytes of SHA-256('payload' || randomness || name)
"""
import hashlib
import json
import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CHAIN = '8990e7a9aaed2ffed73dbd7092123d6f289930540d7651336225dc172e51b2ce'


def main():
    rules = json.load(open(os.path.join(HERE, 'rules.json')))
    names = [p['name'] for p in json.load(open(os.path.join(HERE, 'pool.json')))['pool']]
    url = f"https://api.drand.sh/{CHAIN}/public/{rules['round']}"
    r = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'draw'}), timeout=30).read())
    assert r['round'] == rules['round']
    assert hashlib.sha256(bytes.fromhex(r['signature'])).hexdigest() == r['randomness']
    rnd = bytes.fromhex(r['randomness'])
    order = sorted(names, key=lambda n: hashlib.sha256(rnd + n.encode()).digest())
    pay = {n: hashlib.sha256(b'payload' + rnd + n.encode()).hexdigest()[:32] for n in order + rules['brief']}
    with open(os.path.join(HERE, 'draw.json'), 'w') as f:
        json.dump(dict(round=r['round'], randomness=r['randomness'], signature=r['signature'], trial=rules['trial'],
                       order=order, payload=pay), f, indent=1)
        f.write('\n')
    print('the trial:', ', '.join(order[:rules['trial']]))


main()
