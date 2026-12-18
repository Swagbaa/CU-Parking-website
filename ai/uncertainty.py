"""AI direction 3 — UNCERTAINTY.

"Will I find a spot at 17:00 if I don't book?" has no certain answer. We model the
number of occupied walk-in spots as a Beta-Binomial random variable:
  * the occupancy share p is itself uncertain: p ~ Beta(a, b), fitted by the method of
    moments to the ML forecast's mean and spread;
  * given p, each of the n open spots is taken with probability p (Binomial).
P(at least one free spot) = 1 - P(all n occupied).
"""
from math import exp, lgamma


def beta_params(mean, std):
    mean = min(max(mean, 0.01), 0.99)
    var = max(std * std, 1e-4)
    common = max(mean * (1 - mean) / var - 1, 0.5)
    return mean * common, (1 - mean) * common


def _lbeta(a, b):
    return lgamma(a) + lgamma(b) - lgamma(a + b)


def betabinom_pmf(k, n, a, b):
    return exp(lgamma(n + 1) - lgamma(k + 1) - lgamma(n - k + 1) + _lbeta(k + a, n - k + b) - _lbeta(a, b))


def p_spot_free(n_open, mean, std):
    """Probability that at least one of n_open walk-in spots is free."""
    if n_open <= 0:
        return 0.0
    a, b = beta_params(mean, std)
    return 1 - betabinom_pmf(n_open, n_open, a, b)
