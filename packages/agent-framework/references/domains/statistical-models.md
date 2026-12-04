# Statistical models library and reference shelf

Verified: 2026-12-03. Start with the simplest interpretable baseline (mean, persistence, OLS, or logistic regression) and an honest out-of-sample split before adding hierarchical, Bayesian, or gradient-boosted models.

## Core modeling and diagnostics libraries

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [scipy/scipy](https://github.com/scipy/scipy) | Distributions, hypothesis tests, numerical optimization | Probability distributions, confidence intervals, MLE, or convex optimization |
| [statsmodels/statsmodels](https://github.com/statsmodels/statsmodels) | Classical statistics (OLS, GLM, mixed-effects, ARIMA, diagnostics) | Inference, standard errors, p-values, regression diagnostics, or econometrics |
| [scikit-learn/scikit-learn](https://github.com/scikit-learn/scikit-learn) | Pipelines, cross-validation, calibration, regularized models | Supervised tabular modeling with leak-free preprocessing pipelines |
| [dmlc/xgboost](https://github.com/dmlc/xgboost) | Gradient-boosted decision trees | Non-linear tabular prediction once linear/GLM baselines plateau |
| [microsoft/LightGBM](https://github.com/microsoft/LightGBM) | Fast histogram-based gradient boosting | Large tabular datasets or fast cross-validation sweeps |
| [pymc-devs/pymc](https://github.com/pymc-devs/pymc) | Probabilistic programming and MCMC (NUTS) in Python | Hierarchical/partial-pooling models, small-sample shrinkage, and full posterior uncertainty |
| [arviz-devs/arviz](https://github.com/arviz-devs/arviz) | Bayesian diagnostics (`R-hat`, ESS, PPC, LOO-CV) | Checking sampler convergence and posterior predictive fit on PyMC or Stan models |
| [Nixtla/statsforecast](https://github.com/Nixtla/statsforecast) | Fast statistical time-series forecasting (AutoARIMA, ETS, Theta) | Forecasting many time series with rigorous seasonal baselines |
| [py-why/dowhy](https://github.com/py-why/dowhy) | Causal graph modeling, identification, and refutation tests | Separating causal effect from observational correlation |
| [optuna/optuna](https://github.com/optuna/optuna) | Bayesian hyperparameter optimization with pruning | Structured tuning inside nested or walk-forward validation |

## Canonical references and agent skills

| Repo | What it is for | Reach for it when |
| --- | --- | --- |
| [rmcelreath/stat_rethinking_2024](https://github.com/rmcelreath/stat_rethinking_2024) | Bayesian workflow, DAGs, multilevel models, causal thinking | Designing hierarchical models or avoiding collider/confounder mistakes |
| [pymc-devs/pymc-resources](https://github.com/pymc-devs/pymc-resources) | Applied Bayesian case studies and model-checking notebooks | Translating a domain problem (sports, pricing, survival, A/B) into PyMC |
| [CamDavidsonPilon/Probabilistic-Programming-and-Bayesian-Methods-for-Hackers](https://github.com/CamDavidsonPilon/Probabilistic-Programming-and-Bayesian-Methods-for-Hackers) | Practical intuition for probabilistic modeling in Python | Quick applied recipes for Bayesian inference and loss functions |
| [trevorhastie/ISLP](https://github.com/trevorhastie/ISLP) | *Introduction to Statistical Learning* (Python labs) | Resampling, shrinkage, splines, GAMs, and tree-based model selection |
| [google-research/tuning_playbook](https://github.com/google-research/tuning_playbook) | Systematic empirical model tuning methodology | Running disciplined experiments instead of ad-hoc knob-twisting |
| [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | Large catalog of scientific, statistical, and ML agent skills | Surveying domain-specific statistical or scientific workflows |

## Rules

- **Prevent leakage:** fit every scaler, imputer, encoder, and feature selector strictly inside the training fold (`sklearn.pipeline.Pipeline`).
- **Respect time order:** sequential or seasonal data uses walk-forward / expanding-window validation, never random k-fold.
- **Beat a dumb baseline first:** log the metric of a trivial baseline (last value, league/class mean, simple GLM) before claiming a complex model helps.
- **Check uncertainty and calibration:** report sample size `n`, interval width/CI, and calibration (Brier / log-loss / reliability curve) alongside point metrics; for MCMC check `R-hat < 1.01`, effective sample size, and zero divergences.
- **Reproducibility:** pin random seeds, version feature transformations in `core/`, and record the dataset snapshot hash alongside every backtest result.
