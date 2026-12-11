"""One-shot embedder self-test: model download, dims, prefix semantics, cosine sanity."""
import os
import math

os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
os.environ["HF_HOME"] = r"C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api\.hf-cache"
# Локальная копия модели (без сети). Заполняется curl-ом через hf-mirror/huggingface.co.
os.environ.setdefault(
    "COPILOT_RAG_MODEL_DIR",
    r"C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api\.hf-cache\e5-small-manual",
)

import sys
sys.path.insert(0, r"C:\Users\vadim.DESKTOP-GM3TMTI\Desktop\DH\ai-sales-copilot\services\api")

from app.rag.embedder import Embedder

emb = Embedder()
emb.warmup()
print("backend:", emb.backend)

q1 = emb.embed_query("сколько стоит подписка на CloudFlow")
q2 = emb.embed_query("цены и тарифы CloudFlow")
q3 = emb.embed_query("как готовить пиццу маргариту")
p1 = emb.embed_passages(["Тариф CloudFlow стоит 12 000 рублей в месяц для команды до 5 человек."])
q1v = emb.embed_query("Тариф CloudFlow стоит 12 000 рублей в месяц для команды до 5 человек.")
d = len(q1)
print("dim:", d)
assert d == 384, f"expected 384 dims, got {d}"

def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    return dot / (na * nb)

sim_related = cosine(q1, q2)
sim_unrelated = cosine(q1, q3)
sim_q_passage = cosine(q1, p1[0])
sim_passage_query = cosine(q1v, p1[0])
norm = math.sqrt(sum(x * x for x in q1))
print(f"cos(q1,q2 related) = {sim_related:.4f}")
print(f"cos(q1,q3 unrelated) = {sim_unrelated:.4f}")
print(f"cos(query, passage same topic) = {sim_q_passage:.4f}")
print(f"cos(query, passage identical text) = {sim_passage_query:.4f}")
print(f"norm of query vector = {norm:.4f} (should be 1.0 after normalization)")
assert sim_related > sim_unrelated, "semantic ordering broken"
print("SELFTEST PASSED")
