import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import redis
from sandbox import run_untrusted_code, shutdown_all_pools

r = redis.Redis(
    host="127.0.0.1",
    port=6379,
    db=0,
    decode_responses=True,
)

MAX_CONCURRENT_JOBS = 6
executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_JOBS)
# Semaphore applies backpressure so we only pop from Redis when a worker slot is free
concurrency_slots = threading.Semaphore(MAX_CONCURRENT_JOBS)

def process_job(job: dict):
    job_id = job["job_id"]
    language = job.get("language", "python")
    try:
        print(f"[Worker] Executing {language} job {job_id}...")
        r.setex(f"job:{job_id}", 3600, json.dumps({"status": "running"}))

        result = run_untrusted_code(job["code"], language=language)

        r.setex(f"job:{job_id}", 3600, json.dumps(result))
        print(f"[Worker] Finished {language} job {job_id} in {result['latency_ms']}ms")
    except Exception as e:
        r.setex(
            f"job:{job_id}",
            3600,
            json.dumps({"status": "error", "exit_code": -1, "output": str(e), "latency_ms": 0}),
        )
    finally:
        # Release slot so the main loop can pull the next job from Redis
        concurrency_slots.release()

def start_worker():
    print(f"Ignis Parallel Worker listening (max {MAX_CONCURRENT_JOBS} concurrent jobs)...")
    try:
        while True:
            # Wait until at least 1 of the 6 execution slots is free
            concurrency_slots.acquire()

            raw_job = r.rpop("ignis:queue")
            if raw_job is None:
                concurrency_slots.release()
                time.sleep(0.05)
                continue

            job = json.loads(raw_job)
            executor.submit(process_job, job)
    except KeyboardInterrupt:
        print("\n[Worker] Shutting down worker pool and cleaning up containers...")
    finally:
        executor.shutdown(wait=False)
        shutdown_all_pools()

if __name__ == "__main__":
    start_worker()
