"""PIN_CONCURRENCY ContextVar 必须在并发 worker 之间相互隔离。

修 race 前：job_runner 用 os.environ["DCU_PIN_CONCURRENCY"] = str(n) 传值，
两个 worker 同时写不同值时后写的把先写的覆盖，先 worker 的 pipeline 读到
错值——下面"old behavior"测试演示这种污染。

修后：改 contextvars.ContextVar；每个 ThreadPool worker 跑 callable 时
runtime 自动给它复制一份父 context (PEP 567)，写互不可见。
"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from core.pipeline.controller import PIN_CONCURRENCY


def test_context_var_isolates_concurrent_writes():
    """两个 worker set 不同值后 get，必须各自拿回自己写入的值。"""
    barrier = threading.Barrier(2)

    def worker(value: int) -> int:
        PIN_CONCURRENCY.set(value)
        barrier.wait()  # 两 worker 都已 set 后再读，强制制造时序冲突
        return PIN_CONCURRENCY.get()

    with ThreadPoolExecutor(max_workers=2) as ex:
        f_low = ex.submit(worker, 2)
        f_high = ex.submit(worker, 8)
        assert f_low.result() == 2
        assert f_high.result() == 8


def test_context_var_default():
    """未 set 时返回模块定义的 default。"""
    def read() -> int:
        return PIN_CONCURRENCY.get()

    with ThreadPoolExecutor(max_workers=1) as ex:
        assert ex.submit(read).result() == 8


def test_env_var_no_longer_consulted():
    """controller 不应该再读 os.environ['DCU_PIN_CONCURRENCY']。
    如果有人不小心改回去，这个测试会 fail。"""
    src = (__import__("core.pipeline.controller",
                      fromlist=["__file__"])).__file__
    text = open(src).read()
    assert 'os.environ.get("DCU_PIN_CONCURRENCY"' not in text
    assert 'os.environ["DCU_PIN_CONCURRENCY"' not in text


def test_env_var_no_longer_consulted_in_l0_probe():
    src = (__import__("core.pipeline.l0_probe",
                      fromlist=["__file__"])).__file__
    text = open(src).read()
    assert 'os.environ.get("DCU_PIN_CONCURRENCY"' not in text
    assert 'os.environ["DCU_PIN_CONCURRENCY"' not in text
