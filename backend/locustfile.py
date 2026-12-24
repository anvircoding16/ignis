import random
import time
from locust import HttpUser, between, task

SUBMISSIONS = [
    {
        "language": "python",
        "code": "print(sum(i * i for i in range(500)))",
    },
    {
        "language": "javascript",
        "code": "console.log(Array.from({length: 500}, (_, i) => i * i).reduce((a, b) => a + b, 0));",
    },
    {
        "language": "cpp",
        "code": "#include <iostream>\nint main() { long s = 0; for(int i=0; i<500; ++i) s += i*i; std::cout << s << std::endl; return 0; }",
    },
]

class IgnisUser(HttpUser):
    # Wait 0.5 to 1.5 seconds between submissions per simulated user
    wait_time = between(0.5, 1.5)

    @task
    def submit_and_poll(self):
        payload = random.choice(SUBMISSIONS)

        # 1. Submit code to queue
        with self.client.post("/submit", json=payload, catch_response=True) as res:
            if res.status_code != 200:
                res.failure(f"Submit failed: {res.status_code}")
                return
            job_id = res.json().get("job_id")

        # 2. Poll /status/{job_id} until completed or timeout
        start_poll = time.perf_counter()
        while time.perf_counter() - start_poll < 10.0:
            with self.client.get(f"/status/{job_id}", name="/status/[job_id]", catch_response=True) as status_res:
                if status_res.status_code != 200:
                    status_res.failure(f"Status error: {status_res.status_code}")
                    return

                data = status_res.json()
                if data.get("status") in {"completed", "timeout", "error"}:
                    if data.get("exit_code") != 0:
                        status_res.failure(f"Non-zero exit: {data.get('output')}")
                    return

            time.sleep(0.1)
