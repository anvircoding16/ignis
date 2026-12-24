import base64
import queue
import threading
import time
import docker

client = docker.from_env()

LANGUAGE_CONFIG = {
    "python": {
        "image": "python:3.11-alpine",
        "pool_size": 2,
    },
    "javascript": {
        "image": "node:20-alpine",
        "pool_size": 2,
    },
    "cpp": {
        "image": "frolvlad/alpine-gxx",
        "pool_size": 2,
    },
}

class ContainerPool:
    def __init__(self, image: str, pool_size: int = 2):
        self.image = image
        self.pool_size = pool_size
        self.warm_containers = queue.Queue(maxsize=pool_size)
        self._shutdown = False

        print(f"[Pool:{image}] Warming up {pool_size} containers...")
        for _ in range(pool_size):
            self._add_warm_container()
        print(f"[Pool:{image}] Ready!")

    def _create_isolated_container(self):
        return client.containers.run(
            image=self.image,
            command=["sleep", "infinity"],
            detach=True,
            network_disabled=True,
            mem_limit="128m",
            memswap_limit="128m",                # <-- Add 1: disables swap
            nano_cpus=500_000_000,
            pids_limit=64,
            read_only=True,
            cap_drop=["ALL"],                    # <-- Add 2: drops all Linux capabilities
            security_opt=["no-new-privileges"],  # <-- Add 3: blocks privilege escalation
            tmpfs={"/tmp": "size=16m,exec"},
            labels={"ignis.pool": "true"},
        )

    def _add_warm_container(self):
        if self._shutdown:
            return
        try:
            container = self._create_isolated_container()
            self.warm_containers.put(container)
        except Exception as e:
            print(f"[Pool Error:{self.image}] {e}")

    def acquire(self):
        try:
            return self.warm_containers.get(timeout=2)
        except queue.Empty:
            print(f"[Pool Warning:{self.image}] Pool empty! Falling back to cold start.")
            return self._create_isolated_container()

    def recycle_async(self, container):
        def _cleanup_and_replace():
            try:
                container.remove(force=True)
            except Exception:
                pass
            self._add_warm_container()

        threading.Thread(target=_cleanup_and_replace, daemon=True).start()

    def shutdown(self):
        self._shutdown = True
        while not self.warm_containers.empty():
            c = self.warm_containers.get_nowait()
            try:
                c.remove(force=True)
            except Exception:
                pass

# Spin up warm pools for all supported languages
POOLS = {
    lang: ContainerPool(image=cfg["image"], pool_size=cfg["pool_size"])
    for lang, cfg in LANGUAGE_CONFIG.items()
}

def shutdown_all_pools():
    for pool in POOLS.values():
        pool.shutdown()

def _build_exec_command(language: str, user_code: str, timeout_sec: int) -> list[str]:
    # Base64-encode user code to eliminate shell quoting/escaping bugs
    b64_code = base64.b64encode(user_code.encode("utf-8")).decode("ascii")

    if language == "python":
        shell_cmd = f"echo {b64_code} | base64 -d > /tmp/main.py && timeout -s KILL {timeout_sec} python /tmp/main.py"
    elif language == "javascript":
        shell_cmd = f"echo {b64_code} | base64 -d > /tmp/main.js && timeout -s KILL {timeout_sec} node /tmp/main.js"
    elif language == "cpp":
        shell_cmd = (
            f"echo {b64_code} | base64 -d > /tmp/main.cpp && "
            f"timeout -s KILL {timeout_sec} g++ -O2 /tmp/main.cpp -o /tmp/main && "
            f"timeout -s KILL {timeout_sec} /tmp/main"
        )
    else:
        raise ValueError(f"Unsupported language: {language}")

    return ["sh", "-c", shell_cmd]

def run_untrusted_code(user_code: str, language: str = "python", timeout_sec: int = 3) -> dict:
    if language not in POOLS:
        return {
            "status": "error",
            "exit_code": -1,
            "output": f"Unsupported language '{language}'. Choose from: {list(POOLS.keys())}",
            "latency_ms": 0,
        }

    pool = POOLS[language]
    container = pool.acquire()
    start_time = time.perf_counter()

    try:
        exec_cmd = _build_exec_command(language, user_code, timeout_sec)
        exit_code, output_bytes = container.exec_run(
            cmd=exec_cmd,
            stdout=True,
            stderr=True,
            demux=False,
        )
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logs = output_bytes.decode("utf-8", errors="replace").strip()

        if exit_code == 137:
            return {
                "status": "timeout",
                "exit_code": 137,
                "output": f"Execution Timed Out ({timeout_sec}s limit)",
                "latency_ms": round(elapsed_ms, 2),
            }

        return {
            "status": "completed",
            "exit_code": exit_code,
            "output": logs,
            "latency_ms": round(elapsed_ms, 2),
        }
    except Exception as e:
        return {
            "status": "error",
            "exit_code": -1,
            "output": str(e),
            "latency_ms": round((time.perf_counter() - start_time) * 1000, 2),
        }
    finally:
        pool.recycle_async(container)