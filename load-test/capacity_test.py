import random

from locust import HttpUser, LoadTestShape, task

TEXTS = [
    "I love this product",
    "The delivery was late and the packaging was damaged, very disappointing.",
    "Great value for the price, works exactly as described and arrived early.",
    "Not sure how I feel about this, it has some good points but also some problems.",
]


class InferenceUser(HttpUser):
    @task
    def predict(self):
        self.client.post("/predict", json={"text": random.choice(TEXTS)})


class StepRamp(LoadTestShape):
    step_seconds = 15
    max_users = 20
    last_step = 0

    def tick(self):
        step = int(self.get_run_time() // self.step_seconds) + 1
        if step != self.last_step:
            self.last_step = step
            if self.runner:
                self.runner.stats.reset_all()
        if step > self.max_users:
            return None
        return step, 1