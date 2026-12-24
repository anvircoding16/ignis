import json
import time
import redis
from sandbox import run_untrusted_code, shutdown_all_pools

r = redis.Redis(
    host="127.0.0.1",
    port=6379,
    db=0,
    decode_responses=True,
)

def start_worker():
    print("Ignis Worker listening for jobs on 'ignis:queue'...")
    try:
        while True:
            raw_job = r.rpop("ignis:queue")
            if raw_job is None:
                time.sleep(0.1)
                continue

            job = json.loads(raw_job)
            job_id = job["job_id"]

            language = job.get("language", "python")

            print(f"[Worker] Executing job {job_id}...")
            r.setex(f"job:{job_id}", 3600, json.dumps({"status": "running"}))

            result = run_untrusted_code(job["code"], language=language)

            r.setex(f"job:{job_id}", 3600, json.dumps(result))
            print(f"[Worker] Finished job {job_id} in {result['latency_ms']}ms")
    except KeyboardInterrupt:
        print("\n[Worker] Shutting down and cleaning up container pool...")
    finally:
        shutdown_all_pools()

if __name__ == "__main__":
    start_worker()