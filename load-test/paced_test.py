import random

from locust import HttpUser, LoadTestShape, constant_throughput, task

TEXTS = [
    "I love this product",
    "The delivery was late and the packaging was damaged, very disappointing.",
    "Great value for the price, works exactly as described and arrived early.",
    "Not sure how I feel about this, it has some good points but also some problems.",
]


class PacedUser(HttpUser):
    wait_time = constant_throughput(1)  # 1 request/s per user, so users = target rps

    @task
    def predict(self):
        self.client.post("/predict", json={"text": random.choice(TEXTS)})


class PacedSteps(LoadTestShape):
    step_seconds = 30
    first_users = 3
    last_users = 14
    last_step = 0

    def tick(self):
        step = int(self.get_run_time() // self.step_seconds)
        users = self.first_users + step
        if users > self.last_users:
            return None
        if step != self.last_step:
            self.last_step = step
            if self.runner:
                self.runner.stats.reset_all()
        return users, 5