"""Opt-in load profile for public and authenticated AURA-SHIELD API paths.

Run only against a deployment you own:
  locust -f locustfile.py --host http://127.0.0.1:8000

The default profile measures health/config latency. Set AURA_LOAD_EMAIL and
AURA_LOAD_PASSWORD to exercise authenticated read paths with a test account.
"""
import os

from locust import HttpUser, between, tag, task


class AuraUser(HttpUser):
    wait_time = between(0.2, 1.0)

    def on_start(self):
        self.token = None
        email, password = os.getenv("AURA_LOAD_EMAIL"), os.getenv("AURA_LOAD_PASSWORD")
        if email and password:
            response = self.client.post("/api/auth/login", json={"email": email, "password": password}, name="auth/login")
            if response.ok:
                self.token = response.json().get("token")

    @tag("public")
    @task(4)
    def health(self):
        self.client.get("/api/health", name="health")

    @tag("public")
    @task(2)
    def config(self):
        self.client.get("/api/config/status", name="config/status")

    @tag("intelligence")
    @task(1)
    def protected_assistant_intelligence(self):
        if self.token:
            self.client.get("/api/assistant/intelligence", headers={"Authorization": f"Bearer {self.token}"},
                            name="assistant/intelligence")

    @tag("risk")
    @task(3)
    def risk_point(self):
        if self.token:
            self.client.get("/api/risk/point?lat=12.9716&lon=77.5946&time_bucket=evening&day_type=weekday",
                            headers={"Authorization": f"Bearer {self.token}"}, name="risk/point")

    @tag("risk")
    @task(2)
    def risk_analyze(self):
        if self.token:
            self.client.post("/api/risk/analyze", headers={"Authorization": f"Bearer {self.token}"},
                             json={"lat": 12.9716, "lon": 77.5946, "source": "manual",
                                   "label": "load-test", "time_bucket": "evening", "day_type": "weekday"},
                             name="risk/analyze")

    @tag("rag")
    @task(2)
    def rag_retrieval(self):
        if self.token:
            self.client.get("/api/assistant/resources?q=someone%20is%20following%20me",
                            headers={"Authorization": f"Bearer {self.token}"}, name="assistant/resources")

    @tag("assistant")
    @task(1)
    def assistant_workflow(self):
        if self.token:
            self.client.post("/api/assistant/workflow", headers={"Authorization": f"Bearer {self.token}"},
                             json={"query": "What should I do if I feel unsafe walking home?"},
                             name="assistant/workflow")

    @tag("assistant")
    @task(1)
    def assistant_chat(self):
        if self.token:
            self.client.post("/api/assistant/chat", headers={"Authorization": f"Bearer {self.token}"},
                             json={"message": "What should I do if I feel unsafe walking home?"},
                             name="assistant/chat")
