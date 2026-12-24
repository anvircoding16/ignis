import queue
import threading
import time
import docker

client = docker.from_env()

class ContainerPool:
    def __init__(self, image: str = "python:3.11-alpine", pool_size: int = 3):
        self.image = image
        self.pool_size = pool_size
        self.warm_containers = queue.Queue(maxsize=pool_size)
        self._shutdown = False

        print(f"[Pool] Warming up {pool_size} isolated containers...")
        for _ in range(pool_size):
            self._add_warm_container()
        print("[Pool] Ready! All warm containers online.")

    def _create_isolated_container(self):
        return client.containers.run(
            image=self.image,
            command=["sleep", "infinity"],   # Keep container alive & idle
            detach=True,
            network_disabled=True,           # Zero internet access
            mem_limit="128m",                # 128MB RAM cap
            nano_cpus=500_000_000,           # 0.5 CPU core cap
            pids_limit=64,                   # Stop fork bombs
            read_only=True,                  # Immutable root filesystem
            labels={"ignis.pool": "true"},   # Tag for easy cleanup
        )

    def _add_warm_container(self):
        if self._shutdown:
            return
        try:
            container = self._create_isolated_container()
            self.warm_containers.put(container)
        except Exception as e:
            print(f"[Pool Error] Failed to spawn container: {e}")

    def acquire(self):
        try:
            # Grab an already-warmed container immediately
            return self.warm_containers.get(timeout=2)
        except queue.Empty:
            # Fallback to cold-start if traffic spikes past pool size
            print("[Pool Warning] Pool empty! Falling back to cold start.")
            return self._create_isolated_container()

    def recycle_async(self, container):
        """Destroy used container and replenish pool in background so worker isn't blocked."""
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

# Initialize a global pool of 3 warm containers when worker starts
pool = ContainerPool(pool_size=3)

def run_untrusted_code(user_code: str, timeout_sec: int = 3) -> dict:
    container = pool.acquire()
    start_time = time.perf_counter()

    # Run python inside the warm container with Linux `timeout` to kill infinite loops
    exec_cmd = ["timeout", "-s", "KILL", str(timeout_sec), "python", "-c", user_code]

    try:
        exit_code, output_bytes = container.exec_run(
            cmd=exec_cmd,
            stdout=True,
            stderr=True,
            demux=False,
        )
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        logs = output_bytes.decode("utf-8", errors="replace").strip()

        # Exit code 137 means Linux `timeout -s KILL` terminated the process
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
        # Never reuse a dirty container—destroy & replace asynchronously!
        pool.recycle_async(container)
