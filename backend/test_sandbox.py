import time
import docker

client = docker.from_env()

def run_untrusted_code(user_code: str):
    start_time = time.perf_counter()
    
    # Spin up an isolated container with strict resource and security limits
    container = client.containers.run(
        image="python:3.11-alpine",
        command=["python", "-c", user_code],
        detach=True,
        network_disabled=True,       # Completely blocks internet access
        mem_limit="128m",            # Caps RAM at 128MB
        nano_cpus=500_000_000,       # Caps at 0.5 CPU core
        pids_limit=64,               # Stops fork bombs
        read_only=True,              # Prevents writing files to disk
    )
    
    try:
        # Enforce a 3-second timeout to kill infinite loops
        result = container.wait(timeout=3)
        logs = container.logs(stdout=True, stderr=True).decode("utf-8")
        elapsed_ms = (time.perf_counter() - start_time) * 1000
        return {
            "exit_code": result.get("StatusCode"),
            "output": logs.strip(),
            "latency_ms": round(elapsed_ms, 2)
        }
    except Exception:
        container.kill()
        return {"exit_code": -1, "output": "Execution Timed Out (3s limit)", "latency_ms": 3000}
    finally:
        container.remove(force=True)

if __name__ == "__main__":
    print("Test 1 (Normal math):", run_untrusted_code("print(sum(i*i for i in range(100)))"))
    print("Test 2 (Infinite loop):", run_untrusted_code("while True: pass"))
    print("Test 3 (Network attempt):", run_untrusted_code("import urllib.request; urllib.request.urlopen('https://google.com')"))