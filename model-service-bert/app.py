import socket
import threading

import torch
from fastapi import FastAPI
from pydantic import BaseModel
from transformers import pipeline

torch.set_num_threads(1)
app = FastAPI()
lock = threading.Lock()  # one inference at a time per replica

clf = pipeline("sentiment-analysis", model="distilbert-base-uncased-finetuned-sst-2-english")
clf("warm up")


class Request(BaseModel):
    text: str


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/predict")
def predict(req: Request):
    with lock:
        r = clf(req.text, truncation=True)[0]
    return {"label": r["label"].lower(), "score": round(r["score"], 3), "replica": socket.gethostname()}