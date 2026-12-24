import time
import docker

client = docker.from_env()

def run_untrusted_code(user_code: str, timeout_sec: int = 3) -> dict:
    start_time = time.perf_counter()
    
    container = client.containers.run(
        image="python:3.11-alpine",
        command=["python", "-c", user_code],
        detach=True,
        network_disabled=True,
        mem_limit="128m",
        nano_cpus=500_000_000,
        pids_limit=64,
        read_only=True,
    )
    
    try:
        result = container.wait(timeout=timeout_sec)
        logs = container.logs(stdout=True, stderr=True).decode("utf-8")
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        return {
            "status": "completed",
            "exit_code": result.get("StatusCode"),
            "output": logs.strip(),
            "latency_ms": round(elapsed_ms, 2),
        }
    except Exception:
        container.kill()
        return {
            "status": "timeout",
            "exit_code": -1,
            "output": f"Execution Timed Out ({timeout_sec}s limit)",
            "latency_ms": timeout_sec * 1000,
        }
    finally:
        container.remove(force=True)
