"""AI direction 6 — NEURAL NETWORKS.

A small multilayer perceptron (6 inputs → 8 tanh hidden units → 1 sigmoid output),
written from scratch and trained with backpropagation + stochastic gradient descent on
binary cross-entropy. It predicts the probability that a reservation becomes a no-show;
the operator dashboard shows this risk for every upcoming booking.

shortcut: trained on synthetic past bookings (a hidden rule plus randomness); retrain on the
reservations table once enough real completed/no-show bookings exist.
"""
import json
import math
import random
from pathlib import Path

WEIGHTS = Path(__file__).with_name("neural_weights.json")


def features(lead_h, hour, weekend, past_rate, dur_h):
    a = 2 * math.pi * hour / 24
    return [min(lead_h, 168) / 168, math.sin(a), math.cos(a), float(weekend), past_rate, min(dur_h, 12) / 12]


def _hidden_rule(lead_h, hour, weekend, past_rate, dur_h):
    far = lead_h > 48
    z = -2.6 + 3.0 * past_rate + 1.1 * far + 0.9 * (hour < 9) + 0.5 * weekend - 0.15 * dur_h + 1.5 * past_rate * far
    return 1 / (1 + math.exp(-z))


def synthetic_data(n=1600, seed=3):
    rng = random.Random(seed)
    X, y = [], []
    for _ in range(n):
        args = (rng.expovariate(1 / 30), rng.randrange(7, 22), rng.random() < 0.2,
                rng.choice([0, 0, 0, 0, 0.1, 0.25, 0.5, 1.0]), rng.choice([1, 1.5, 2, 3, 4, 6, 8]))
        X.append(features(*args))
        y.append(1 if rng.random() < _hidden_rule(*args) else 0)
    return X, y


def _sigmoid(z):
    return 1 / (1 + math.exp(-max(-30.0, min(30.0, z))))


class MLP:
    def __init__(self, n_in=6, n_hidden=8, seed=1):
        rng = random.Random(seed)
        self.W1 = [[rng.gauss(0, 1 / math.sqrt(n_in)) for _ in range(n_in)] for _ in range(n_hidden)]
        self.b1 = [0.0] * n_hidden
        self.W2 = [rng.gauss(0, 1 / math.sqrt(n_hidden)) for _ in range(n_hidden)]
        self.b2 = 0.0

    def forward(self, x):
        h = [math.tanh(sum(w * xi for w, xi in zip(row, x)) + b) for row, b in zip(self.W1, self.b1)]
        return h, _sigmoid(sum(w * hi for w, hi in zip(self.W2, h)) + self.b2)

    def predict(self, x):
        return self.forward(x)[1]

    def train(self, X, y, epochs=40, lr=0.05, seed=0):
        rng = random.Random(seed)
        order = list(range(len(X)))
        for _ in range(epochs):
            rng.shuffle(order)
            for i in order:
                x = X[i]
                h, p = self.forward(x)
                d_out = p - y[i]  # gradient of cross-entropy w.r.t. the output pre-activation
                for j, hj in enumerate(h):
                    d_hid = d_out * self.W2[j] * (1 - hj * hj)  # backpropagate through tanh
                    self.W2[j] -= lr * d_out * hj
                    self.b1[j] -= lr * d_hid
                    row = self.W1[j]
                    for k, xk in enumerate(x):
                        row[k] -= lr * d_hid * xk
                self.b2 -= lr * d_out
        return self


def log_loss(ps, ys):
    return -sum(math.log(max(p, 1e-9)) if y else math.log(max(1 - p, 1e-9)) for p, y in zip(ps, ys)) / len(ys)


def _train_and_save():
    X, y = synthetic_data()
    cut = int(len(X) * 0.8)
    net = MLP().train(X[:cut], y[:cut])
    preds = [net.predict(x) for x in X[cut:]]
    base = sum(y[:cut]) / cut
    metrics = {"test_log_loss": round(log_loss(preds, y[cut:]), 3),
               "baseline_log_loss": round(log_loss([base] * len(preds), y[cut:]), 3),
               "test_accuracy": round(sum((p > 0.5) == bool(t) for p, t in zip(preds, y[cut:])) / len(preds), 3),
               "train_samples": cut, "test_samples": len(preds)}
    WEIGHTS.write_text(json.dumps({"W1": net.W1, "b1": net.b1, "W2": net.W2, "b2": net.b2, "metrics": metrics}))
    return net, metrics


def load():
    try:
        data = json.loads(WEIGHTS.read_text())
    except (OSError, ValueError):
        return _train_and_save()
    net = MLP()
    net.W1, net.b1, net.W2, net.b2 = data["W1"], data["b1"], data["W2"], data["b2"]
    return net, data["metrics"]


NET, METRICS = load()


def no_show_risk(lead_h, hour, weekend, past_rate, dur_h):
    return NET.predict(features(lead_h, hour, weekend, past_rate, dur_h))
