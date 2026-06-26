import threading
import fakeredis

from backend.storage import JobStore


def test_concurrent_allocate_slug_unique():
    store = JobStore(fakeredis.FakeRedis(decode_responses=True), 3600)
    out = []

    def w():
        for _ in range(20):
            out.append(store.allocate_slug())

    threads = [threading.Thread(target=w) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()

    idxs = [int(s.split("_", 1)[0]) for s in out]
    assert len(set(idxs)) == len(out), "slug idx 出现重复"
    assert min(idxs) == 1
    assert max(idxs) == 100
